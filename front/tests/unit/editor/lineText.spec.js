import { setLineText } from "../../../src/editor/lineText";

const line = (html) => {
    const el = document.createElement("div");
    el.innerHTML = html
        .replace(/\[/g, '<span class="r6o-annotation">')
        .replace(/\]/g, "</span>");
    return el;
};
const annotated = (el) =>
    [...el.querySelectorAll(".r6o-annotation")].map((span) => span.textContent);

describe("setLineText", () => {
    it.each([
        ["nothing", "The [quick] fox", "The quick fox", ["quick"], false],
        ["an insertion before", "The [quick] fox", "The very quick fox", ["quick"], true],
        ["a deletion before", "La bi[b]lioteca", "La bblioteca", ["b"], true],
        ["a deletion after", "La bi[b]lioteca", "La bibioteca", ["b"], true],
        ["changes on both sides", "The [quick] fox", "the quick box", ["quick"], true],
        ["a change inside", "The [quick] fox", "The quack fox", ["quack"], true],
        ["a new first character", "The [quick] fox", "The Quick fox", ["Quick"], true],
        ["a deletion across the end", "The [quick] fox", "The quifox", ["qui"], true],
        ["the deletion of the text", "The [quick] fox", "The  fox", [], true],
        ["a change next to nested ones", "[a [b] c] d", "a b c e", ["a b c", "b"], true],
    ])("keeps annotations after %s", (_name, html, content, expected, changed) => {
        const el = line(html);
        expect(setLineText(el, content)).toBe(changed);
        expect(el.textContent).toBe(content);
        expect(annotated(el)).toEqual(expected);
    });

    it("sets the text of a line without annotations", () => {
        const el = line("");
        expect(setLineText(el, "a <b> c")).toBe(false);
        expect(el.textContent).toBe("a <b> c");
    });
});
