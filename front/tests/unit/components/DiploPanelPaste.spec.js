jest.mock("@recogito/recogito-js", () => ({ Recogito: jest.fn() }));
jest.mock("floating-vue", () => ({ Dropdown: {} }));

import DiploPanel from "../../../vue/components/DiploPanel.vue";

const { methods } = DiploPanel;

// [ and ] mark an annotation, | the cursor or both ends of the selection
const paste = (lines, text) => {
    document.body.innerHTML = `<div id="diplomatic-lines">${lines
        .map((l) => `<div>${l}</div>`)
        .join("")
        .replace(/\[/g, '<span class="r6o-annotation" data-id="1">')
        .replace(/\]/g, "</span>")}</div>`;
    const marks = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
        const node = walker.currentNode;
        let offset;
        while ((offset = node.data.indexOf("|")) >= 0) {
            node.deleteData(offset, 1);
            marks.push([node, offset]);
        }
    }
    document.querySelectorAll(".r6o-annotation").forEach((el) => (el.annotation = { id: 1 }));
    const [start, end = start] = marks;
    getSelection().setBaseAndExtent(...start, ...end);

    const ctx = { insertPastedText: methods.insertPastedText, constrainLineNumber: jest.fn() };
    const event = {
        clipboardData: { getData: () => text },
        stopPropagation: jest.fn(),
        preventDefault: jest.fn(),
    };
    methods.onPaste.call(ctx, event);
    expect(event.preventDefault).toHaveBeenCalled();
    expect(ctx.constrainLineNumber).toHaveBeenCalled();
    document.querySelectorAll(".r6o-annotation").forEach((el) =>
        expect(el.annotation).toEqual({ id: 1 })
    );
    const result = [...document.querySelectorAll("#diplomatic-lines > div")].map((el) =>
        el.innerHTML.replace(/<span[^>]*>/g, "[").replace(/<\/span>/g, "]")
    );
    // the cursor is after the pasted text
    const { anchorNode, anchorOffset } = getSelection();
    expect(anchorNode.data.slice(0, anchorOffset).endsWith(text.split("\n").pop())).toBe(true);
    return result;
};

describe("DiploPanel paste", () => {
    it.each([
        ["into a line", ["one| two"], "X", ["oneX two"]],
        ["into an empty line", ["one", "|<br>"], "X", ["one", "X"]],
        ["over a selection", ["o|ne t|wo"], "X", ["oXwo"]],
        ["after an annotation", ["a [word] end|"], "X", ["a [word] endX"]],
        ["before an annotation", ["a| [word] end"], "X", ["aX [word] end"]],
        ["into an annotation", ["a [wo|rd] end"], "X", ["a [woXrd] end"]],
        ["lines into a line", ["one| two", "three"], "X\nY\nZ", ["oneX", "Y", "Z two", "three"]],
        ["lines after an annotation", ["a [word] en|d"], "X\nY", ["a [word] enX", "Yd"]],
        ["lines into an annotation", ["a [wo|rd] end"], "X\nY", ["a [wo]X", "[Yrd] end"]],
        ["over several lines", ["a [word] en|d", "gone", "th|e end"], "X", ["a [word] enXe end"]],
        ["lines over several lines", ["o|ne", "t|wo", "three"], "X\nY", ["oX", "Ywo", "three"]],
    ])("pastes %s", (_name, lines, text, expected) => {
        expect(paste(lines, text)).toEqual(expected);
    });
});
