//! Shared access to the inert HTML DOM.

use std::iter::from_fn;

use html2text::{Element, Handle};

pub(crate) fn has_tag(node: &Handle, tag: &str) -> bool {
    matches!(&node.data, Element { name, .. } if &*name.local == tag)
}

pub(crate) fn elements(root: &Handle) -> impl Iterator<Item = Handle> {
    let mut pending = vec![root.clone()];
    from_fn(move || {
        let node = pending.pop()?;
        pending.extend(node.children.borrow().iter().rev().cloned());
        Some(node)
    })
}

pub(crate) fn attribute(node: &Handle, key: &str) -> Option<String> {
    let Element { attrs, .. } = &node.data else {
        return None;
    };
    attrs
        .borrow()
        .iter()
        .find(|attribute| &*attribute.name.local == key)
        .map(|attribute| attribute.value.to_string())
}
