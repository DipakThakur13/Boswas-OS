//! Password checks and changes through PAM, and the password database.
//!
//! This is the only module of the shell with foreign function calls: a
//! minimal binding to the libpam functions an authentication and a change
//! of an expired password need, and getpwnam_r. The lock screen runs as the
//! logged-in user, so PAM verifies that user's own password (pam_unix uses
//! its setgid helper for that; pam_sss asks SSSD); no privilege is
//! involved. The login screen runs as greetd's unprivileged user: greetd
//! itself authenticates, and the greeter only changes an expired password of
//! a work or school account here (`boswas-password`, which reaches SSSD
//! only), because greetd does not run pam_chauthtok.

use std::{
    cell::RefCell,
    ffi::{c_char, c_int, c_void, CStr, CString},
    ptr,
};

use zeroize::Zeroizing;

const PAM_SUCCESS: c_int = 0;
const PAM_BUF_ERR: c_int = 5;
const PAM_NEW_AUTHTOK_REQD: c_int = 12;
const PAM_CONV_ERR: c_int = 19;
const PAM_PROMPT_ECHO_OFF: c_int = 1;
const PAM_PROMPT_ECHO_ON: c_int = 2;
const PAM_ERROR_MSG: c_int = 3;
const PAM_TEXT_INFO: c_int = 4;
const PAM_CHANGE_EXPIRED_AUTHTOK: c_int = 0x0020;
/// Upper bound on messages in one conversation round (Linux-PAM's own).
const PAM_MAX_NUM_MSG: c_int = 32;
/// Messages of a password change kept to explain a refusal, and their length.
const MAX_MESSAGES: usize = 8;
const MAX_MESSAGE_CHARS: usize = 200;

#[repr(C)]
struct PamMessage {
    msg_style: c_int,
    msg: *const c_char,
}

#[repr(C)]
struct PamResponse {
    resp: *mut c_char,
    resp_retcode: c_int,
}

#[repr(C)]
struct PamConv {
    conv: Option<
        unsafe extern "C" fn(c_int, *mut *const PamMessage, *mut *mut PamResponse, *mut c_void) -> c_int,
    >,
    appdata_ptr: *mut c_void,
}

#[link(name = "pam")]
extern "C" {
    fn pam_start(service: *const c_char, user: *const c_char, conv: *const PamConv, handle: *mut *mut c_void) -> c_int;
    fn pam_authenticate(handle: *mut c_void, flags: c_int) -> c_int;
    fn pam_acct_mgmt(handle: *mut c_void, flags: c_int) -> c_int;
    fn pam_chauthtok(handle: *mut c_void, flags: c_int) -> c_int;
    fn pam_end(handle: *mut c_void, status: c_int) -> c_int;
}

/// What the conversation callback answers with, and what PAM said.
struct Credentials {
    user: CString,
    password: Zeroizing<Vec<u8>>,
    /// A password change: hidden prompts that ask for a new password get this one.
    new_password: Option<Zeroizing<Vec<u8>>>,
    /// The error and information messages of the conversation (a password change explains a refusal with them).
    messages: RefCell<Vec<String>>,
}

/// Which password a hidden prompt asks for during a change: the new one for
/// "New password:", "Retype new password:", "Reenter new Password:", the
/// current one for everything else ("Current Password:", "(current) UNIX
/// password:"). The greeter and the lock screen do not set a locale, so the
/// modules write their prompts in English.
pub fn asks_for_new(prompt: &str) -> bool {
    prompt.to_lowercase().contains("new")
}

/// Answers PAM's prompts: the password for hidden prompts (during a change,
/// the new one where a new one is asked for), the user name for visible
/// ones, nothing for messages (which are kept).
unsafe extern "C" fn converse(
    count: c_int,
    messages: *mut *const PamMessage,
    responses: *mut *mut PamResponse,
    data: *mut c_void,
) -> c_int {
    if count <= 0 || count > PAM_MAX_NUM_MSG || messages.is_null() || responses.is_null() || data.is_null() {
        return PAM_CONV_ERR;
    }
    // SAFETY: `data` is the `Credentials` passed to `pam_start` below; it
    // outlives the PAM transaction.
    let credentials = unsafe { &*(data as *const Credentials) };
    // PAM frees the array and each answer with free(), so both come from
    // the C allocator.
    // SAFETY: calloc with a non-zero, bounded element count.
    let array = unsafe { libc::calloc(count as usize, std::mem::size_of::<PamResponse>()) } as *mut PamResponse;
    if array.is_null() {
        return PAM_BUF_ERR;
    }
    for i in 0..count as usize {
        // SAFETY: Linux-PAM passes `count` valid message pointers.
        let message = unsafe { *messages.add(i) };
        if message.is_null() {
            continue;
        }
        // SAFETY: checked non-null above; valid for the callback's duration.
        let (style, text) = unsafe { ((*message).msg_style, (*message).msg) };
        let prompt = if text.is_null() {
            String::new()
        } else {
            // SAFETY: PAM's message texts are NUL-terminated strings valid for the callback's duration.
            unsafe { CStr::from_ptr(text) }.to_string_lossy().into_owned()
        };
        let answer: Option<&[u8]> = match style {
            PAM_PROMPT_ECHO_OFF => match &credentials.new_password {
                Some(new) if asks_for_new(&prompt) => Some(new),
                _ => Some(&credentials.password),
            },
            PAM_PROMPT_ECHO_ON => Some(credentials.user.as_bytes()),
            PAM_ERROR_MSG | PAM_TEXT_INFO => {
                let mut kept = credentials.messages.borrow_mut();
                let line: String = prompt.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(MAX_MESSAGE_CHARS).collect();
                if !line.is_empty() && kept.len() < MAX_MESSAGES {
                    kept.push(line);
                }
                None
            }
            _ => None,
        };
        if let Some(bytes) = answer {
            // SAFETY: malloc of len + 1 bytes, filled and NUL-terminated
            // before use; PAM takes ownership.
            unsafe {
                let copy = libc::malloc(bytes.len() + 1) as *mut u8;
                if copy.is_null() {
                    for j in 0..i {
                        libc::free((*array.add(j)).resp as *mut c_void);
                    }
                    libc::free(array as *mut c_void);
                    return PAM_BUF_ERR;
                }
                ptr::copy_nonoverlapping(bytes.as_ptr(), copy, bytes.len());
                *copy.add(bytes.len()) = 0;
                (*array.add(i)).resp = copy as *mut c_char;
            }
        }
    }
    // SAFETY: `responses` is a valid out-pointer provided by PAM.
    unsafe { *responses = array };
    PAM_SUCCESS
}

/// The answer of a password check.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Check {
    /// The password is right and the account may be used.
    Ok,
    /// Wrong password, unknown user, locked or expired account, refused by policy.
    Denied,
    /// The password is right, but it has expired (or must be changed at the next sign-in).
    MustChange,
}

/// Checks `password` for `user` against the PAM service `service`
/// (`/etc/pam.d/<service>`). Blocks for as long as PAM does (a failed
/// attempt is delayed by design), so call it from a worker thread.
pub fn check(service: &str, user: &str, password: Zeroizing<String>) -> Check {
    let (Ok(service), Ok(user)) = (CString::new(service), CString::new(user)) else {
        return Check::Denied;
    };
    if password.contains('\0') {
        return Check::Denied;
    }
    let credentials = Credentials {
        user: user.clone(),
        password: Zeroizing::new(password.as_bytes().to_vec()),
        new_password: None,
        messages: RefCell::new(Vec::new()),
    };
    drop(password);
    let conversation = PamConv {
        conv: Some(converse),
        appdata_ptr: &credentials as *const Credentials as *mut c_void,
    };
    let mut handle: *mut c_void = ptr::null_mut();
    // SAFETY: all pointers are valid for the duration of the transaction;
    // `credentials` and `conversation` live until after `pam_end`.
    unsafe {
        if pam_start(service.as_ptr(), user.as_ptr(), &conversation, &mut handle) != PAM_SUCCESS || handle.is_null() {
            return Check::Denied;
        }
        let mut status = pam_authenticate(handle, 0);
        if status == PAM_SUCCESS {
            // An expired or locked account must not unlock the session.
            status = pam_acct_mgmt(handle, 0);
        }
        pam_end(handle, status);
        match status {
            PAM_SUCCESS => Check::Ok,
            PAM_NEW_AUTHTOK_REQD => Check::MustChange,
            _ => Check::Denied,
        }
    }
}

/// Changes the expired password of `user` from `old` to `new` through the
/// PAM service `service` (pam_chauthtok with PAM_CHANGE_EXPIRED_AUTHTOK).
/// The error is a sentence for the person: the module's own explanation
/// where it gave one (the domain's password rules), else a general one.
/// Blocks; call it from a worker thread.
pub fn change_expired(service: &str, user: &str, old: Zeroizing<String>, new: Zeroizing<String>) -> Result<(), String> {
    const REFUSED: &str = "The password could not be changed. It may not meet your organisation's password rules.";
    let (Ok(service), Ok(user)) = (CString::new(service), CString::new(user)) else {
        return Err(REFUSED.into());
    };
    if old.contains('\0') || new.contains('\0') || new.is_empty() {
        return Err(REFUSED.into());
    }
    let credentials = Credentials {
        user: user.clone(),
        password: Zeroizing::new(old.as_bytes().to_vec()),
        new_password: Some(Zeroizing::new(new.as_bytes().to_vec())),
        messages: RefCell::new(Vec::new()),
    };
    drop((old, new));
    let conversation = PamConv {
        conv: Some(converse),
        appdata_ptr: &credentials as *const Credentials as *mut c_void,
    };
    let mut handle: *mut c_void = ptr::null_mut();
    // SAFETY: as in `check`: every pointer outlives the transaction.
    let status = unsafe {
        if pam_start(service.as_ptr(), user.as_ptr(), &conversation, &mut handle) != PAM_SUCCESS || handle.is_null() {
            return Err(REFUSED.into());
        }
        let status = pam_chauthtok(handle, PAM_CHANGE_EXPIRED_AUTHTOK);
        pam_end(handle, status);
        status
    };
    if status == PAM_SUCCESS {
        return Ok(());
    }
    // The module's explanation, without its information lines ("Password expired. Change your password now.").
    let messages = credentials.messages.borrow();
    let reason = messages.iter().rev().find(|m| !m.to_lowercase().contains("change your password now"));
    Err(match reason {
        Some(reason) => format!("The password could not be changed: {reason}"),
        None => REFUSED.into(),
    })
}

/// The name the password database knows `name` by (for a work or school
/// account typed as `DOMAIN\name` or `name@domain`, SSSD's canonical
/// `name@domain`), or None when it does not know the name.
pub fn canonical_user(name: &str) -> Option<String> {
    lookup_user(name).map(|(canonical, _)| canonical)
}

/// (the canonical name, the full name or "") of `name` in the password database (files, SSSD, ...).
pub fn lookup_user(name: &str) -> Option<(String, String)> {
    let cname = CString::new(name).ok()?;
    let mut buffer = vec![0u8; 16 * 1024];
    // SAFETY: an all-zero passwd is a valid value for an out-parameter.
    let mut entry: libc::passwd = unsafe { std::mem::zeroed() };
    let mut found: *mut libc::passwd = ptr::null_mut();
    // SAFETY: every pointer is valid for the call; the strings getpwnam_r
    // stores point into `buffer`, which outlives their use below.
    let status = unsafe {
        libc::getpwnam_r(cname.as_ptr(), &mut entry, buffer.as_mut_ptr() as *mut c_char, buffer.len(), &mut found)
    };
    if status != 0 || found.is_null() || entry.pw_name.is_null() {
        return None;
    }
    // SAFETY: pw_name points to a NUL-terminated string inside `buffer`.
    let canonical = unsafe { CStr::from_ptr(entry.pw_name) }.to_str().ok()?.to_owned();
    let gecos = if entry.pw_gecos.is_null() {
        String::new()
    } else {
        // SAFETY: pw_gecos, when set, points to a NUL-terminated string inside `buffer`.
        unsafe { CStr::from_ptr(entry.pw_gecos) }.to_string_lossy().split(',').next().unwrap_or("").trim().to_owned()
    };
    (!canonical.is_empty()).then_some((canonical, gecos))
}

/// The login name and full name of the user running this process, from the
/// password database.
pub fn current_user() -> (String, String) {
    let uid = rustix::process::getuid().as_raw();
    let fallback = std::env::var("USER").unwrap_or_else(|_| "user".into());
    let Ok(passwd) = std::fs::read_to_string("/etc/passwd") else {
        return (fallback.clone(), fallback);
    };
    parse_passwd(&passwd, uid).unwrap_or((fallback.clone(), fallback))
}

/// The (login, full name) of `uid` in passwd(5) text.
pub fn parse_passwd(passwd: &str, uid: u32) -> Option<(String, String)> {
    passwd.lines().find_map(|line| {
        let mut fields = line.split(':');
        let login = fields.next()?;
        let _password = fields.next()?;
        if fields.next()?.parse::<u32>().ok()? != uid {
            return None;
        }
        let _gid = fields.next()?;
        // GECOS: "Full Name,room,phone,..."
        let full = fields.next().unwrap_or("").split(',').next().unwrap_or("").trim();
        Some((login.to_owned(), if full.is_empty() { login.to_owned() } else { full.to_owned() }))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn passwd_lookup_uses_the_first_gecos_field() {
        let passwd = "root:x:0:0:root:/root:/bin/bash\nasha:x:1000:1000:Asha Rao,,,:/home/asha:/bin/bash\n\
                      svc:x:999:999::/var/lib/svc:/usr/sbin/nologin\nbroken line\n";
        assert_eq!(parse_passwd(passwd, 1000), Some(("asha".into(), "Asha Rao".into())));
        assert_eq!(parse_passwd(passwd, 999), Some(("svc".into(), "svc".into())));
        assert_eq!(parse_passwd(passwd, 4242), None);
    }

    #[test]
    fn nonsense_credentials_are_refused_without_calling_pam() {
        assert_eq!(check("boswas\0lock", "user", Zeroizing::new("x".into())), Check::Denied);
        assert_eq!(check("boswas-lock", "us\0er", Zeroizing::new("x".into())), Check::Denied);
        assert_eq!(check("boswas-lock", "user", Zeroizing::new("a\0b".into())), Check::Denied);
        assert!(change_expired("boswas-password", "user", Zeroizing::new("old".into()), Zeroizing::new(String::new())).is_err());
        assert!(change_expired("boswas-password", "us\0er", Zeroizing::new("a".into()), Zeroizing::new("b".into())).is_err());
    }

    #[test]
    fn an_unknown_service_or_wrong_password_fails_closed() {
        // Without /etc/pam.d/boswas-test-missing PAM falls back to "other",
        // which denies; either way the answer must be "no".
        assert_eq!(check("boswas-test-missing", "boswas-no-such-user", Zeroizing::new("definitely wrong".into())), Check::Denied);
        assert!(change_expired("boswas-test-missing", "boswas-no-such-user", Zeroizing::new("a".into()), Zeroizing::new("b".into())).is_err());
    }

    #[test]
    fn prompts_for_the_new_password_are_told_apart() {
        // pam_sss, pam_unix and pam_pwquality, as they ask.
        for prompt in ["New Password: ", "Reenter new Password: ", "New password: ", "Retype new password: "] {
            assert!(asks_for_new(prompt), "{prompt}");
        }
        for prompt in ["Current Password: ", "Current password: ", "(current) UNIX password: ", "Password: "] {
            assert!(!asks_for_new(prompt), "{prompt}");
        }
    }

    #[test]
    fn the_password_database_is_asked_by_name() {
        assert_eq!(canonical_user("root").as_deref(), Some("root"));
        assert_eq!(canonical_user("boswas-no-such-user"), None);
        assert_eq!(canonical_user("bad\0name"), None);
    }

    /// Against a real domain: `DOMAIN\name` is known by SSSD's `name@domain`.
    /// `BOSWAS_PAM_CANONICAL='BOSWAS\alice=alice@boswas.test' cargo test -p boswas-shell -- --ignored canonical_domain_names`
    #[test]
    #[ignore = "needs a joined domain"]
    fn canonical_domain_names() {
        let Ok(spec) = std::env::var("BOSWAS_PAM_CANONICAL") else {
            return;
        };
        let (typed, expected) = spec.split_once('=').unwrap();
        assert_eq!(canonical_user(typed).as_deref(), Some(expected));
        assert!(!lookup_user(typed).unwrap().1.is_empty(), "the full name comes along");
    }

    /// Against a real domain (the Samba AD lab of the identity work): an
    /// account whose password must be changed is changed through
    /// /etc/pam.d/boswas-password, unprivileged, as the login screen does.
    /// `BOSWAS_PAM_CHANGE=user:old:new cargo test -p boswas-shell -- --ignored change_an_expired_password`
    #[test]
    #[ignore = "needs a domain account whose password has expired"]
    fn change_an_expired_password() {
        let Ok(spec) = std::env::var("BOSWAS_PAM_CHANGE") else {
            return;
        };
        let mut parts = spec.splitn(3, ':');
        let (user, old, new) = (parts.next().unwrap(), parts.next().unwrap(), parts.next().unwrap());
        assert_eq!(check("boswas-lock", user, Zeroizing::new(old.into())), Check::MustChange, "the account must change its password");
        change_expired("boswas-password", user, Zeroizing::new(old.into()), Zeroizing::new(new.into())).unwrap();
        assert_eq!(check("boswas-lock", user, Zeroizing::new(new.into())), Check::Ok, "the new password works");
        assert_eq!(check("boswas-lock", user, Zeroizing::new(old.into())), Check::Denied, "the old one does not");
    }
}
