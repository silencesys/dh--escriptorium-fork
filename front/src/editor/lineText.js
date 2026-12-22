import { diffChars } from "diff";

// replaces `count` characters at `offset` without touching the elements around the text
function replaceChars(el, offset, count, text) {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const node of nodes) {
        const length = node.length;
        if (offset > length || (count && offset === length)) {
            offset -= length;
            continue;
        }
        const removed = Math.min(count, length - offset);
        node.replaceData(offset, removed, text);
        count -= removed;
        if (!count) return;
        offset = 0;
        text = "";
    }
}

/**
 * Set the text of a line, but keep the highlights of its annotations: only the
 * characters which differ are changed. Returns true if the line has (or had) annotations
 * and its text has changed, so that their positions need an update.
 */
export function setLineText(el, content) {
    const current = el.textContent;
    if (current === content) return false;
    if (!el.querySelector(".r6o-annotation")) {
        el.textContent = content;
        return false;
    }
    const parts = diffChars(current, content);
    let offset = 0;
    for (let i = 0; i < parts.length; i++) {
        const { added, removed, value } = parts[i];
        if (removed) {
            const replacement = parts[i + 1]?.added ? parts[++i].value : "";
            replaceChars(el, offset, value.length, replacement);
            offset += replacement.length;
        } else {
            if (added) replaceChars(el, offset, 0, value);
            offset += value.length;
        }
    }
    // the text of these annotations was deleted
    el.querySelectorAll(".r6o-annotation").forEach((span) => {
        if (!span.textContent) span.remove();
    });
    return true;
}
