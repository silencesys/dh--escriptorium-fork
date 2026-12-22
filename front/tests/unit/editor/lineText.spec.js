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
        ["nothing", "The [quick] fox", "The quick fox", ["quick"]],
        ["an insertion before", "The [quick] fox", "The very quick fox", ["quick"]],
        ["a deletion before", "La bi[b]lioteca", "La bblioteca", ["b"]],
        ["a deletion after", "La bi[b]lioteca", "La bibioteca", ["b"]],
        ["changes on both sides", "The [quick] fox", "the quick box", ["quick"]],
        ["a change inside", "The [quick] fox", "The quack fox", ["quack"]],
        ["a new first character", "The [quick] fox", "The Quick fox", ["Quick"]],
        ["a deletion across the end", "The [quick] fox", "The quifox", ["qui"]],
        ["the deletion of the text", "The [quick] fox", "The  fox", []],
        ["a change next to nested ones", "[a [b] c] d", "a b c e", ["a b c", "b"]],
        ["an insertion at the end", "The quick [fox]", "The quick fox jumps", ["fox"]],
        ["an insertion at the start", "[quick] fox", "A quick fox", ["quick"]],
        ["an insertion between two", "[a][b]", "a-b", ["a", "b"]],
        ["an insertion before a nested one", "[a [b] c]", "a xb c", ["a xb c", "b"]],
        ["an insertion after a nested one", "[a [b] c]", "a bx c", ["a bx c", "b"]],
    ])("keeps annotations after %s", (_name, html, content, expected) => {
        const el = line(html);
        setLineText(el, content);
        expect(el.textContent).toBe(content);
        expect(annotated(el)).toEqual(expected);
    });

    it("sets the text of a line without annotations", () => {
        const el = line("");
        setLineText(el, "a <b> c");
        expect(el.textContent).toBe("a <b> c");
    });
});
