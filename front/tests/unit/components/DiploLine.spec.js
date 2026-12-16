import DiploLine from "../../../vue/components/DiploLine.vue";

const orderWatcher = DiploLine.options.watch["line.order"];

describe("DiploLine", () => {
    describe("line.order watcher", () => {
        it("repositions element and updates content when parentNode exists", () => {
            const ctx = {
                $parent: { sortLineElements: jest.fn() },
                getEl: jest.fn(() => ({ parentNode: {} })),
                line: { order: 1, currentTrans: { content: "hello" } },
                setElContent: jest.fn(),
            };
            orderWatcher.call(ctx, 1, 0);
            expect(ctx.$parent.sortLineElements).toHaveBeenCalled();
            expect(ctx.setElContent).toHaveBeenCalledWith("hello");
        });
    });

    it("moves a new line to its place unless it is the last one", async () => {
        const $parent = {
            $refs: { diplomaticLines: { childElementCount: 2 } },
            allLines: [{ pk: 5 }, { pk: 2 }],
            appendLine: jest.fn(),
            sortLineElements: jest.fn(),
        };
        const mount = async (pk) => {
            [].concat(DiploLine.options.mounted).pop().call({ $parent, line: { pk } });
            await Vue.nextTick();
        };
        await mount(2);
        expect($parent.sortLineElements).not.toHaveBeenCalled();
        await mount(5);
        expect($parent.sortLineElements).toHaveBeenCalled();
    });

    describe("line.currentTrans watcher", () => {
        const { methods, watch } = DiploLine.options;
        const update = (n, o) => {
            const el = document.createElement("div");
            el.innerHTML = 'a <span class="r6o-annotation">word</span>';
            const recalculateAnnotationSelectors = jest.fn();
            watch["line.currentTrans"].call(
                {
                    getEl: () => el,
                    setElContent: methods.setElContent,
                    $nextTick: (fn) => fn(),
                    $parent: { recalculateAnnotationSelectors },
                },
                n,
                o,
            );
            return { el, recalculateAnnotationSelectors };
        };

        it("keeps the annotations and updates their positions after an edit", () => {
            const { el, recalculateAnnotationSelectors } = update(
                { transcription: 1, content: "one word" },
                { transcription: 1, content: "a word" },
            );
            expect(el.textContent).toBe("one word");
            expect(el.querySelector(".r6o-annotation").textContent).toBe("word");
            expect(recalculateAnnotationSelectors).toHaveBeenCalled();
        });

        it("removes the annotations of the previous transcription layer", () => {
            const { el, recalculateAnnotationSelectors } = update(
                { transcription: 2, content: "a word" },
                { transcription: 1, content: "a word" },
            );
            expect(el.innerHTML).toBe("a word");
            expect(recalculateAnnotationSelectors).not.toHaveBeenCalled();
        });
    });
});
