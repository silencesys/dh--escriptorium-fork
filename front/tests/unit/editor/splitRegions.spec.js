/**
 * paper.js needs a canvas under jsdom, but not under node
 * @jest-environment node
 */
import paper from "paper/dist/paper-core";

global.window = global;
const { Segmenter } = require("../../../src/baseline.editor");

const makeSegmenter = (polygon) => {
    const segmenter = Object.create(Segmenter.prototype);
    const makeRegion = (segments, type) => {
        const region = {
            type,
            polygonPath: new paper.Path({ segments, closed: true, insert: false }),
            refresh: jest.fn(),
            updateDataFromCanvas: jest.fn(),
        };
        segmenter.regions.push(region);
        return region;
    };
    segmenter.regions = [];
    segmenter.createRegion = (_order, segments, type) => makeRegion(segments, type);
    makeRegion(polygon, "MainZone");
    return segmenter;
};

const cut = (segmenter, from, to) =>
    segmenter.splitRegionsByPath(
        new paper.Path.Rectangle({ from, to, insert: false }),
    );

const boxes = (segmenter) =>
    segmenter.regions
        .map((r) => r.polygonPath.bounds)
        .map((b) => [b.left, b.top, b.right, b.bottom].map((n) => Math.round(n) + 0))
        .sort((a, b) => a[0] - b[0] || a[1] - b[1]);

describe("Segmenter.splitRegionsByPath", () => {
    beforeAll(() => new paper.Project());

    const U = [[0, 0], [10, 0], [10, 50], [40, 50], [40, 0], [50, 0], [50, 60], [0, 60]];
    const W = [
        [0, 0], [10, 0], [10, 50], [40, 50], [40, 0], [50, 0],
        [50, 50], [80, 50], [80, 0], [90, 0], [90, 60], [0, 60],
    ];

    it("shortens a region in two places at once", () => {
        const segmenter = makeSegmenter(U);
        cut(segmenter, [-5, -5], [55, 20]);
        expect(boxes(segmenter)).toEqual([[0, 20, 50, 60]]);
        expect(segmenter.regions[0].updateDataFromCanvas).toHaveBeenCalled();
    });

    it("keeps all pieces of a region", () => {
        const segmenter = makeSegmenter(W);
        cut(segmenter, [-5, 20], [95, 30]);
        expect(boxes(segmenter)).toEqual([
            [0, 0, 10, 20],
            [0, 30, 90, 60],
            [40, 0, 50, 20],
            [80, 0, 90, 20],
        ]);
        expect(segmenter.regions.map((r) => r.type)).toEqual(Array(4).fill("MainZone"));
    });

    it("ignores regions which are not cut or locked", () => {
        const segmenter = makeSegmenter(U);
        cut(segmenter, [100, 100], [120, 120]);
        segmenter.regions[0].locked = true;
        cut(segmenter, [-5, 20], [55, 30]);
        expect(boxes(segmenter)).toEqual([[0, 0, 50, 60]]);
    });
});
