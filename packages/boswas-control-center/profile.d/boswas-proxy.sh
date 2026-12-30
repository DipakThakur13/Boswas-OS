# Boswas OS: the proxy you set in Settings > Network & internet > Proxy, for your
# session and every login shell.
#
# Installed by boswas-control-center as /etc/profile.d/boswas-proxy.sh and read
# by /etc/profile: by the desktop session (boswas-session) and by login shells.
# Settings keeps the proxy of an account in
#   ~/.config/environment.d/90-boswas-proxy.conf
# as NAME=value lines (http_proxy, https_proxy, all_proxy, no_proxy, their
# upper-case forms, auto_proxy). systemd's user manager reads that file itself
# (environment.d(5)); the programs the desktop starts get their environment
# from the session, so the same lines are exported here. Without the file
# nothing is set and nothing is taken away: a proxy an administrator set for
# the whole device (/etc/environment) stays as it is.
#
# The file is read, never run: only the nine names, only values made of the
# characters a proxy address has (no space, quote, $, backslash or backquote),
# at most 64 lines. A line that is anything else is skipped.
case "${XDG_CONFIG_HOME:-}" in
	/*) boswas_proxy_file="$XDG_CONFIG_HOME/environment.d/90-boswas-proxy.conf" ;;
	*) boswas_proxy_file="${HOME:-}/.config/environment.d/90-boswas-proxy.conf" ;;
esac
if [ -f "$boswas_proxy_file" ] && [ ! -L "$boswas_proxy_file" ] && [ -r "$boswas_proxy_file" ]; then
	boswas_proxy_lines=0
	while IFS= read -r boswas_proxy_line || [ -n "$boswas_proxy_line" ]; do
		boswas_proxy_lines=$((boswas_proxy_lines + 1))
		[ "$boswas_proxy_lines" -le 64 ] || break
		case "$boswas_proxy_line" in
			http_proxy=?*|https_proxy=?*|all_proxy=?*|no_proxy=?*|auto_proxy=?*) ;;
			HTTP_PROXY=?*|HTTPS_PROXY=?*|ALL_PROXY=?*|NO_PROXY=?*) ;;
			*) continue ;;
		esac
		boswas_proxy_value="${boswas_proxy_line#*=}"
		case "$boswas_proxy_value" in
			*[!]A-Za-z0-9._~:/?\&=%+,[-]*) continue ;;
		esac
		[ "${#boswas_proxy_value}" -le 2112 ] || continue
		export "${boswas_proxy_line%%=*}=$boswas_proxy_value"
	done < "$boswas_proxy_file"
fi
unset boswas_proxy_file boswas_proxy_lines boswas_proxy_line boswas_proxy_value
