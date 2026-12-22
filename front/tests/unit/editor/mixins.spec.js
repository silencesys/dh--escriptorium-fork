import { AnnoPanel, BasePanel } from "../../../src/editor/mixins";
import { AnnoPanel, BasePanel, textPositionSelector } from "../../../src/editor/mixins";

describe("BasePanel mixin", () => {
    describe("setRatio", () => {
        it("computes ratio from element width divided by image width", () => {
            const ctx = {
                $el: { firstChild: { clientWidth: 200 } },
                $store: { state: { parts: { image: { size: [400, 300] } } } },
                ratio: 1,
            };
            BasePanel.methods.setRatio.call(ctx);
            expect(ctx.ratio).toBe(0.5);
        });
    });
});

describe("AnnoPanel mixin", () => {
    describe("getAPIAnnotationBody", () => {
        const taxonomy = {
            pk: 7,
            components: [
                { pk: 1, name: "color", allowed_values: ["red", "blue"] },
                { pk: 2, name: "size", allowed_values: ["big", "small"] },
                { pk: 3, name: "note", allowed_values: [] },
            ],
        };
        const getComponents = (body) =>
            AnnoPanel.methods.getAPIAnnotationBody.call(
                { $store: { state: { parts: { pk: 5 } } } },
                { taxonomy, body },
            ).components;

        it("uses the first value of a list which was not changed", () => {
            expect(getComponents([])).toEqual([
                { component: 1, value: "red" },
                { component: 2, value: "big" },
            ]);
        });

        it("keeps the values chosen by the user", () => {
            expect(
                getComponents([
                    { purpose: "attribute-size", value: "small" },
                    { purpose: "attribute-note", value: "torn" },
                ]),
            ).toEqual([
                { component: 2, value: "small" },
                { component: 3, value: "torn" },
                { component: 1, value: "red" },
            ]);
        });
describe("textPositionSelector", () => {
    const position = { type: "TextPositionSelector", start: 37, end: 46 };

    it("finds the position in recogito's selector array", () => {
        const quote = { type: "TextQuoteSelector", exact: "II Angela" };
        expect(textPositionSelector([quote, position])).toBe(position);
    });

    it("accepts the single selector object the API returns (as_w3c)", () => {
        expect(textPositionSelector(position)).toBe(position);
    });

    it("returns undefined when there is no position selector", () => {
        expect(textPositionSelector({ type: "TextQuoteSelector" })).toBeUndefined();
    });

    it("returns undefined when there is no selector at all", () => {
        expect(textPositionSelector(undefined)).toBeUndefined();
    });
});

describe("AnnoPanel.getAPIAnnotationBody", () => {
    it("sends replies along with the first comment", () => {
        const ctx = { $store: { state: { parts: { pk: 32 } } } };
        const annotation = {
            taxonomy: { pk: 3, components: [] },
            body: [
                { type: "TextualBody", purpose: "commenting", value: "question" },
                { type: "TextualBody", purpose: "replying", value: "answer" },
            ],
        };
        const body = AnnoPanel.methods.getAPIAnnotationBody.call(ctx, annotation);
        expect(body.comments).toEqual(["question", "answer"]);
        expect(body.taxonomy).toBe(3);
    });
});
