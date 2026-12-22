import { diffChars } from "diff";

// Inserts text at the start or the end of a text node. Like on the server, text added
// at the edge of an annotation does not belong to it.
function insertAtEdge(el, node, atEnd, text) {
    const sibling = atEnd ? "nextSibling" : "previousSibling";
    let edge = node;
    while (edge.parentNode !== el && !edge[sibling]) edge = edge.parentNode;
    if (edge === node) node.insertData(atEnd ? node.length : 0, text);
    else edge[atEnd ? "after" : "before"](text);
}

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
        if (!count && (offset === 0 || offset === length)) {
            insertAtEdge(el, node, offset > 0, text);
            return;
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
 * characters which differ are changed.
 */
export function setLineText(el, content) {
    const current = el.textContent;
    if (current === content) return;
    if (!el.querySelector(".r6o-annotation")) {
        el.textContent = content;
        return;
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
}
