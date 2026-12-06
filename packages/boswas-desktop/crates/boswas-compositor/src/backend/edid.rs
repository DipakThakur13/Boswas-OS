//! What the desktop shows about a monitor, read from its EDID: who made
//! it, what it is called, and whether it can show HDR.

/// A monitor's maker (the three-letter PNP id, or a well-known name for
/// it) and its model name, when the EDID has them.
pub fn make_and_model(edid: &[u8]) -> (Option<String>, Option<String>) {
    const HEADER: [u8; 8] = [0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00];
    if edid.len() < 128 || edid[..8] != HEADER {
        return (None, None);
    }
    // Manufacturer: three letters packed into two bytes, five bits each.
    let packed = u16::from_be_bytes([edid[8], edid[9]]);
    let letter = |shift: u16| {
        let value = ((packed >> shift) & 0x1F) as u8;
        (1..=26).contains(&value).then(|| (b'A' + value - 1) as char)
    };
    let make = match (letter(10), letter(5), letter(0)) {
        (Some(a), Some(b), Some(c)) => {
            let id: String = [a, b, c].iter().collect();
            Some(maker_name(&id).map_or(id, str::to_owned))
        }
        _ => None,
    };
    // Model: the display descriptor tagged 0xFC, text ended by a line feed.
    let model = (54..=108).step_by(18).find_map(|offset| {
        let d = &edid[offset..offset + 18];
        if d[0] != 0 || d[1] != 0 || d[2] != 0 || d[3] != 0xFC {
            return None;
        }
        let text: String = d[5..18]
            .iter()
            .take_while(|byte| **byte != b'\n')
            .filter(|byte| byte.is_ascii_graphic() || **byte == b' ')
            .map(|byte| *byte as char)
            .collect();
        let text = text.trim().to_owned();
        (!text.is_empty()).then_some(text)
    });
    (make, model)
}

pub use super::Hdr;

/// The HDR facts of an EDID's CTA-861 extension blocks, when it has any.
pub fn hdr(edid: &[u8]) -> Option<Hdr> {
    if edid.len() < 256 {
        return None;
    }
    let extensions = usize::from(edid[126]);
    let mut found: Option<Hdr> = None;
    for block in edid.chunks_exact(128).skip(1).take(extensions) {
        // CTA-861 extension: tag 2; data blocks from byte 4 up to the
        // first detailed timing (byte 2).
        if block[0] != 0x02 {
            continue;
        }
        let end = usize::from(block[2]).clamp(4, 127);
        let mut at = 4;
        while at < end {
            let header = block[at];
            let (tag, length) = (header >> 5, usize::from(header & 0x1F));
            let payload = block.get(at + 1..(at + 1 + length).min(end)).unwrap_or(&[]);
            at += 1 + length;
            // Extended tag blocks: the first payload byte says which.
            if tag != 7 || payload.is_empty() {
                continue;
            }
            let hdr = found.get_or_insert_with(Hdr::default);
            match payload[0] {
                // Colorimetry: bit 7 of the first byte is BT.2020 RGB.
                0x05 if payload.len() >= 2 => hdr.bt2020 = payload[1] & 0x80 != 0,
                // HDR static metadata: transfer functions, then luminance codes.
                0x06 if payload.len() >= 3 => {
                    let eotf = payload[1];
                    hdr.pq = eotf & 0x04 != 0;
                    hdr.hlg = eotf & 0x08 != 0;
                    let code = |i: usize| payload.get(i).copied().filter(|v| *v != 0);
                    hdr.max_luminance = code(3).map(|cv| 50.0 * 2f64.powf(f64::from(cv) / 32.0));
                    hdr.max_frame_average = code(4).map(|cv| 50.0 * 2f64.powf(f64::from(cv) / 32.0));
                    hdr.min_luminance = match (hdr.max_luminance, code(5)) {
                        (Some(max), Some(cv)) => Some(max * (f64::from(cv) / 255.0).powi(2) / 100.0),
                        _ => None,
                    };
                }
                _ => {}
            }
        }
    }
    found
}

/// The names of the makers found most often in the wild.
fn maker_name(id: &str) -> Option<&'static str> {
    Some(match id {
        "ACI" | "AUS" => "ASUS",
        "ACR" => "Acer",
        "AOC" => "AOC",
        "APP" => "Apple",
        "AUO" => "AU Optronics",
        "BNQ" => "BenQ",
        "BOE" => "BOE",
        "CMN" => "Chimei Innolux",
        "DEL" => "Dell",
        "GSM" => "LG",
        "HPN" | "HWP" => "HP",
        "HUA" => "Huawei",
        "IVM" => "Iiyama",
        "LEN" => "Lenovo",
        "LGD" => "LG Display",
        "MSI" => "MSI",
        "PHL" => "Philips",
        "SAM" => "Samsung",
        "SDC" => "Samsung Display",
        "SHP" => "Sharp",
        "SNY" => "Sony",
        "VSC" => "ViewSonic",
        "XMI" => "Xiaomi",
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn edid(maker: [u8; 2], name: Option<&str>) -> Vec<u8> {
        let mut data = vec![0u8; 128];
        data[..8].copy_from_slice(&[0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00]);
        data[8..10].copy_from_slice(&maker);
        if let Some(name) = name {
            let d = &mut data[72..90];
            d[3] = 0xFC;
            let bytes = name.as_bytes();
            d[5..5 + bytes.len()].copy_from_slice(bytes);
            if bytes.len() < 13 {
                d[5 + bytes.len()] = b'\n';
                for byte in &mut d[6 + bytes.len()..] {
                    *byte = b' ';
                }
            }
        }
        data
    }

    #[test]
    fn maker_and_name_are_decoded() {
        // "DEL" = 4, 5, 12 -> 00100 00101 01100.
        let dell = edid([0x10, 0xAC], Some("DELL U2720Q"));
        assert_eq!(make_and_model(&dell), (Some("Dell".into()), Some("DELL U2720Q".into())));
        // An id without a well-known name is shown as it is: "XYZ".
        let packed: u16 = (24 << 10) | (25 << 5) | 26;
        let other = edid(packed.to_be_bytes(), Some("Thirteen char"));
        assert_eq!(make_and_model(&other), (Some("XYZ".into()), Some("Thirteen char".into())));
    }

    /// An EDID with one CTA-861 block holding `blocks` (data blocks).
    fn with_cta(blocks: &[&[u8]]) -> Vec<u8> {
        let mut data = edid([0x10, 0xAC], Some("HDR"));
        data[126] = 1;
        let mut cta = vec![0x02, 0x03, 0, 0];
        for block in blocks {
            cta.extend_from_slice(block);
        }
        cta[2] = cta.len() as u8;
        cta.resize(128, 0);
        data.extend(cta);
        data
    }

    #[test]
    fn hdr_capabilities_are_read_from_the_cta_block() {
        // HDR static metadata: SDR, PQ and HLG; type 1; max 96 (~400 cd/m²), average 80, min 50.
        let monitor = with_cta(&[&[0xE6, 0x06, 0x0D, 0x01, 96, 80, 50], &[0xE3, 0x05, 0xC0, 0x00]]);
        let found = hdr(&monitor).expect("an HDR block");
        assert!(found.pq && found.hlg && found.bt2020 && found.supported());
        let max = found.max_luminance.unwrap();
        assert!((max - 400.0).abs() < 1.0, "{max}");
        let min = found.min_luminance.unwrap();
        assert!((min - max * (50.0f64 / 255.0).powi(2) / 100.0).abs() < 1e-9);
        // Only colorimetry, no HDR transfer function: not supported.
        let wide = hdr(&with_cta(&[&[0xE3, 0x05, 0x80, 0x00]])).unwrap();
        assert!(wide.bt2020 && !wide.supported());
        // An ordinary monitor, a broken block, a short EDID.
        assert_eq!(hdr(&with_cta(&[&[0x23, 0x09, 0x07, 0x07]])), None, "audio only");
        assert_eq!(hdr(&edid([0x10, 0xAC], None)), None);
        let mut broken = with_cta(&[&[0xFF, 0x06]]);
        broken[128 + 2] = 200;
        let _ = hdr(&broken);
        assert_eq!(hdr(&[0u8; 300]), None);
    }

    #[test]
    fn missing_or_broken_data_gives_nothing() {
        assert_eq!(make_and_model(&[]), (None, None));
        assert_eq!(make_and_model(&[0u8; 128]), (None, None), "no EDID header");
        let no_name = edid([0x10, 0xAC], None);
        assert_eq!(make_and_model(&no_name), (Some("Dell".into()), None));
        let bad_maker = edid([0x00, 0x00], Some("X"));
        assert_eq!(make_and_model(&bad_maker).0, None);
        let mut control = edid([0x10, 0xAC], Some("AB"));
        control[77] = 0x07;
        assert_eq!(make_and_model(&control).1.as_deref(), Some("B"), "control characters are dropped");
    }
}
