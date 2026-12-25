import { Segmenter } from "../../../src/baseline.editor";

// Bypass the constructor (which requires paper.js canvas setup) by creating
// an instance directly from the prototype. shadeColor is a pure computation
// method with no paper.js dependencies.
const segmenter = Object.create(Segmenter.prototype);

describe("Segmenter.shadeColor", () => {
    it("darkens a valid hex color by the given percent", () => {
        // #ff0000 at -50%: R=255→127=0x7f, G=0, B=0
        expect(segmenter.shadeColor("#ff0000", -50)).toBe("#7f0000");
    });

    it("lightens a valid hex color by the given percent", () => {
        // #808080 at +100%: each channel doubles, capped at 255=0xff
        expect(segmenter.shadeColor("#808080", 100)).toBe("#ffffff");
    });

    it("returns #808080 when color is undefined", () => {
        expect(segmenter.shadeColor(undefined, -50)).toBe("#808080");
    });

    it("returns #808080 when color is null", () => {
        expect(segmenter.shadeColor(null, -50)).toBe("#808080");
    });
});

describe("Segmenter region color fallback", () => {
    it("uses #808080 when a region type has no entry in regionColors", () => {
        // Simulate the color resolution that happens in Region constructor and refresh():
        //   this.color = segmenter.regionColors[type || "None"] || "#808080"
        const regionColors = { KnownType: "#aabbcc" };

        const colorFor = (type) => regionColors[type || "None"] || "#808080";

        expect(colorFor("KnownType")).toBe("#aabbcc");
        expect(colorFor("UnknownType")).toBe("#808080");
        expect(colorFor(null)).toBe("#808080");
        expect(colorFor(undefined)).toBe("#808080");
        expect(colorFor("None")).toBe("#808080"); // "None" not in regionColors
    });

    it("uses #808080 when regionColors is empty (e.g. after ontology update)", () => {
        const regionColors = {};
        const colorFor = (type) => regionColors[type || "None"] || "#808080";

        expect(colorFor("Background")).toBe("#808080");
        expect(colorFor(undefined)).toBe("#808080");
    });
});

describe("Segmenter of a closed panel", () => {
    const makeSegmenter = ({ width, height }) => {
        const view = { viewSize: "initial", zoom: 1, scale: jest.fn() };
        global.paper = { view };
        const segmenter = Object.create(Segmenter.prototype);
        segmenter.scale = 1;
        segmenter.img = {
            naturalWidth: 100,
            getBoundingClientRect: () => ({ width, height }),
        };
        segmenter.applyRegionMode = jest.fn();
        return { segmenter, view };
    };

    afterEach(() => {
        delete global.paper;
    });

    it("keeps the view while the image is hidden", () => {
        const { segmenter, view } = makeSegmenter({ width: 0, height: 0 });
        segmenter.refresh();
        expect(view.viewSize).toBe("initial");
        expect(view.scale).not.toHaveBeenCalled();
    });

    it("does not change the view of the next segmenter after destroy", () => {
        const { segmenter, view } = makeSegmenter({ width: 200, height: 100 });
        segmenter.events = document.createElement("div");
        // jsdom ignores the signal, so only check that all listeners use it
        const listen = jest.spyOn(document, "addEventListener").mockImplementation();
        segmenter.newUiEnabled = true;
        segmenter.bindGlobalEvents();
        const signals = listen.mock.calls.map(([, , options]) => options.signal);
        listen.mockRestore();
        expect(signals).toHaveLength(3);

        // the new UI fits the view its own way, see below
        segmenter.newUiEnabled = false;
        segmenter.refresh();
        expect(view.viewSize).toEqual([200, 100]);

        view.viewSize = "next";
        segmenter.destroy();
        segmenter.refresh();
        expect(view.viewSize).toBe("next");

        expect(signals.every((signal) => signal.aborted)).toBe(true);
    });

    it("keeps the new UI's view while the panel is hidden", () => {
        const { segmenter, view } = makeSegmenter({ width: 0, height: 0 });
        segmenter.newUiEnabled = true;
        segmenter.canvas = document.createElement("canvas");
        // jsdom has no layout: the parent measures 0 x 0
        document.createElement("div").appendChild(segmenter.canvas);
        segmenter.refresh();
        expect(view.viewSize).toBe("initial");
        expect(view.matrix).toBeUndefined();
    });

    it("drops the new UI's own document listeners on destroy", () => {
        const { segmenter } = makeSegmenter({ width: 200, height: 100 });
        Object.assign(segmenter, {
            newUiEnabled: true,
            mode: "lines",
            selection: { lines: [], regions: [] },
            canvas: document.createElement("canvas"),
            events: document.createElement("div"),
            globalEvents: new AbortController(),
            tool: {},
            makeSelectionRectangle: jest.fn(),
        });
        const listen = jest.spyOn(document, "addEventListener").mockImplementation();
        segmenter.bindModifierKeys();
        segmenter.panCursorUntilUp();
        segmenter.startLassoSelection({});
        const signals = listen.mock.calls.map(([, , options]) => options.signal);
        listen.mockRestore();
        expect(signals).toHaveLength(5);

        segmenter.destroy();
        expect(signals.every((signal) => signal.aborted)).toBe(true);
    });
});
