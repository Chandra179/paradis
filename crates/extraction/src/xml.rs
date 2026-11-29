//! Bounds and verifies XML before snapshot-specific parsing.

use quick_xml::{Reader, events::Event};

pub(crate) const MAX_XML_DEPTH: usize = 64;
pub(crate) const MAX_XML_EVENTS: usize = 100_000;

pub(crate) fn validate_xml(input: &str, expected_roots: &[&str]) -> Result<(), &'static str> {
    let mut reader = Reader::from_str(input);
    reader.config_mut().check_comments = true;
    let mut depth = 0;
    let mut root = false;
    for index in 0..MAX_XML_EVENTS {
        let event = reader.read_event().map_err(|_| "invalid_xml")?;
        match event {
            Event::DocType(_) => return Err("xml_doctype_disallowed"),
            Event::Start(ref element) | Event::Empty(ref element) => {
                if depth >= MAX_XML_DEPTH {
                    return Err("xml_depth_limit");
                }
                if depth == 0 {
                    if root {
                        return Err("invalid_xml");
                    }
                    if !expected_roots.contains(&element.local_name().as_ref()) {
                        return Err("unsupported_xml_root");
                    }
                    root = true;
                }
                for attribute in element.attributes() {
                    attribute
                        .map_err(|_| "invalid_xml")?
                        .normalized_value(quick_xml::XmlVersion::Implicit1_0)
                        .map_err(|_| "invalid_xml")?;
                }
                depth += usize::from(matches!(event, Event::Start(_)));
            }
            Event::End(_) if depth != 0 => depth -= 1,
            Event::End(_) => return Err("invalid_xml"),
            Event::Decl(declaration) => {
                if index != 0 {
                    return Err("invalid_xml");
                }
                if let Some(encoding) = declaration.encoding() {
                    let encoding = encoding.map_err(|_| "invalid_xml")?;
                    if !encoding.eq_ignore_ascii_case("utf-8") {
                        return Err("unsupported_xml_encoding");
                    }
                }
            }
            Event::GeneralRef(reference) => {
                if depth == 0 {
                    return Err("invalid_xml");
                }
                if !matches!(reference.as_ref(), "amp" | "lt" | "gt" | "apos" | "quot")
                    && reference
                        .resolve_char_ref()
                        .map_err(|_| "invalid_xml")?
                        .is_none()
                {
                    return Err("unsupported_xml_entity");
                }
            }
            Event::Text(text)
                if depth == 0
                    && !text
                        .as_ref()
                        .chars()
                        .all(|character| matches!(character, ' ' | '\n' | '\r' | '\t')) =>
            {
                return Err("invalid_xml");
            }
            Event::CData(_) if depth == 0 => return Err("invalid_xml"),
            Event::Eof => return (root && depth == 0).then_some(()).ok_or("invalid_xml"),
            _ => {}
        }
    }
    Err("xml_event_limit")
}
