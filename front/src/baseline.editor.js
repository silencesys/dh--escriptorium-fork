/*
   Baseline editor
   a javascript based baseline segmentation editor,
   requires paper.js.

   Usage:
   var segmenter = new Segmenter(img, options);
   segmenter.load([{baseline: [[0,0],[10,10]], mask: null}]);

   Options:
   lengthThreshold=15
   delayInit=false,
   deletePointBtn=null,
   deleteSelectionBtn=null,
   toggleMasksBtn=null,
   toggleLineModeBtn=null,
   splitBtn=null,
   mergeBtn=null,

 */
import { renameTypes } from "./editor/util/typeNames";

var lastId = 0;
// new UI grab margins, in screen pixels whatever the zoom: around any item
// (baselines, borders, masks) and around its points (corners, baseline points)
const HIT_TOLERANCE = 8;
const HANDLE_TOLERANCE = 10;
// new UI colours: a line's baseline (and the bar at its start) is indigo
// with square handles, its mask (polygon) light blue with round ones, only an
// outline until the line is selected
const BASELINE_COLOR = "#4338ca";
const BASELINE_SELECTED_COLOR = "#3730a3";
const BASELINE_HANDLE_COLOR = "#3730a3";
const BASELINE_HANDLE_INSIDE = "#a5b4fc";
const MASK_COLOR = "#93c5fd";
const MASK_HANDLE_COLOR = "#60a5fa";
const MASK_HANDLE_INSIDE = "#bfdbfe";
const MASK_STROKE_ALPHA = 1;
const MASK_FILL_ALPHA = 0.22;
// paper hit tests only fills with some alpha: an unselected mask keeps a fill
// nobody sees, so clicks inside it still reach it
const MASK_HIT_ALPHA = 0.001;

const withAlpha = (color, alpha) => {
    const c = new paper.Color(color);
    c.alpha = alpha;
    return c;
};

/*
 * New UI handles, a drop-in for Path#_drawSelected (paper 0.12, whose own
 * squares are white inside): the path's outline, then each point as a square
 * (baselines) or a circle (masks), solid when the point is selected and a
 * light tint of the same colour inside when not.
 */
function handleDrawer(round, inside) {
    return function (ctx, matrix) {
        const size = paper.settings.handleSize;
        const half = size / 2;
        const coords = new Array(6);
        const points = this._segments.map((segment) => {
            segment._transformCoordinates(matrix, coords);
            return [coords[0], coords[1], segment._selection & 1];
        });
        ctx.beginPath();
        points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        if (this._closed) ctx.closePath();
        ctx.stroke();
        const color = ctx.fillStyle;
        const shape = (x, y, h) => {
            ctx.beginPath();
            if (round) ctx.arc(x, y, h, 0, Math.PI * 2);
            else ctx.rect(x - h, y - h, h * 2, h * 2);
            ctx.fill();
        };
        points.forEach(([x, y, selected]) => {
            ctx.fillStyle = color;
            shape(x, y, half);
            if (!selected && half > 1.5) {
                ctx.fillStyle = inside;
                shape(x, y, half - 1.5);
            }
        });
        ctx.fillStyle = color;
    };
}
const drawSquareHandles = handleDrawer(false, BASELINE_HANDLE_INSIDE);
const drawRoundHandles = handleDrawer(true, MASK_HANDLE_INSIDE);
// new UI cursors drawn as 16px SVGs (Lucide shapes in a 24 unit box, black
// with a white outline so they show on any image; `hotspot` in pixels)
const svgCursor = (shape, hotspot, fallback) => {
    const svg =
        '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" ' +
        'fill="none" stroke-linecap="round" stroke-linejoin="round">' +
        `<g stroke="white" stroke-width="5.5">${shape}</g>` +
        `<g stroke="black" stroke-width="2.25">${shape}</g></svg>`;
    return `url("data:image/svg+xml,${encodeURIComponent(svg)}") ${hotspot}, ${fallback}`;
};
// over the edge of the selected path: double click adds a point there (pen-tool
// with a plus)
const ADD_POINT_CURSOR = svgCursor(
    '<path d="M15.7 21.3a1 1 0 0 1-1.4 0l-1.6-1.6a1 1 0 0 1 0-1.4l5.6-5.6a1 1 0 0 1 1.4 0' +
        'l1.6 1.6a1 1 0 0 1 0 1.4z"/><path d="m18 13-1.4-6.9a1 1 0 0 0-.7-.8L3.2 2' +
        'a1 1 0 0 0-1.2 1.2l2.9 12.7a1 1 0 0 0 .8.7L13 18"/><path d="m2.3 2.3 7.3 7.3"/><circle cx="11" cy="11" r="2"/>' +
        '<path d="M5 16v6M2 19h6"/>',
    "1 1",
    "copy",
);
// over a point: it can be dragged (move, smaller than the system's)
const MOVE_POINT_CURSOR = svgCursor(
    '<path d="M12 3v18M3 12h18"/><path d="m15 18-3 3-3-3"/><path d="m18 9 3 3-3 3"/>' +
        '<path d="m6 9-3 3 3 3"/><path d="m9 6 3-3 3 3"/>',
    "8 8",
    "move",
);
function generateUniqueId() {
    return lastId++;
}

function contrastingBW(hex) {
    const c = hex.charAt(0)==="#" ? hex.substring(1) : hex;
    const num = parseInt(c, 16);
    const r = num >> 16;
    const g = (num >> 8) & 0xff;
    const b = num & 0xff;
    const lum = 0.299 * r + 0.587 * g + 0.114 * b;
    // threshold ~ 186 (out of 255)
    return lum > 186 ? "#000000" : "#FFFFFF";
}
function polyEq(poly1, poly2) {
    // compares polygons point by point
    // note: null is a singleton.. so we have to compare them separately
    let noPoly = poly1 == null && poly2 == null;
    let samePoly =
        poly1 &&
        poly2 &&
        poly1.length != undefined &&
        poly1.length === poly2.length &&
        poly1.every(
            (pt, index) =>
                pt[0] === poly2[index][0] && pt[1] === poly2[index][1],
        );
    return noPoly || samePoly;
}

function isRightClick(event) {
    return event.which === 3 || event.button === 2;
}

class SegmenterRegion {
    constructor(order, polygon, type, context, segmenter_) {
        this.id = generateUniqueId();
        this.order = order;
        this.segmenter = segmenter_;
        this.polygon = polygon;
        this.type = type;
        this.context = context;
        this.selected = false;
        // when locked, this region is ignored by the cut tool and can be freely
        // drawn/written over (see bindRegionEvents and splitRegionsByPath)
        this.locked = false;
        this.color = this.segmenter.regionColors[type || "None"] || "#808080";
        this.polygonPath = new Path({
            closed: true,
            opacity: 0.5,
            strokeColor: this.color,
            dashOffset: 5 / this.segmenter.getRatio(),
            strokeWidth: 2 / this.segmenter.getRatio(),
            // new UI: in screen pixels, the same at every zoom (not the zoom
            // the region happened to be drawn at)
            ...(this.segmenter.newUiEnabled
                ? { strokeScaling: false, strokeWidth: 2, dashOffset: 5 }
                : {}),
            fillColor: this.segmenter.mode == "regions" ? this.color : null,
            selectedColor: this.segmenter.shadeColor(this.color, -50),
            visible: true,
            segments: this.polygon,
        });

        this.tooltipText = this.type;
        this.segmenter.attachTooltip(this, this.polygonPath);
        const b = this.polygonPath.bounds;
        const pad = 4 / this.segmenter.scale;
        const fontSize = 15 / this.segmenter.scale;

        this.labelText = new PointText({
            content: this.type,
            fontSize: fontSize,
            justification: "center",
            fillColor: contrastingBW(this.color),
            visible: false
        });

        // measure and build a box just above the region
        const tb = this.labelText.bounds;
        this.labelBg = new Path.Rectangle({
            point: [b.x - pad, b.y - tb.height - pad * 2],
            size: [tb.width + pad * 2, tb.height + pad * 2],
            fillColor: this.color,
            visible: false
        });
        const boxCenter = this.labelBg.bounds.center;
        this.labelText.point = new Point(
            boxCenter.x,
            boxCenter.y + fontSize / 3
        );
        this.segmenter.regionsLayer.addChild(this.labelBg);
        this.segmenter.regionsLayer.addChild(this.labelText);
    }

    select() {
        if (this.selected) return;
        this.polygonPath.selected = true;
        this.polygonPath.bringToFront();
        this.segmenter.addToSelection(this);
        this.selected = true;
    }

    unselect() {
        if (!this.selected) return;
        this.polygonPath.selected = false;
        this.segmenter.removeFromSelection(this);
        this.selected = false;
    }

    toggleSelect() {
        if (this.selected) this.unselect();
        else this.select();
    }

    updateDataFromCanvas() {
        let previous = { polygon: this.polygon };
        this.polygonPath.reduce(); // removes unnecessary segments
        this.polygon = this.polygonPath.segments.map((s) => [
            Math.round(s.point.x),
            Math.round(s.point.y),
        ]);
        if (!polyEq(previous.polygon, this.polygon)) {
            this.segmenter.addToUpdateQueue({ regions: [this] });
        }
    }

    update(polygon) {
        if (polygon && polygon.length) {
            this.polygon = polygon;
            if (polygon.length == this.polygonPath.segments.length) {
                // if number of points didn't change make sure to keep selection
                for (let i in this.polygon) {
                    this.polygonPath.segments[i].point = this.polygon[i];
                }
            } else {
                this.polygonPath.removeSegments();
                this.polygonPath.addSegments(this.polygon);
            }
        }
    }

    remove() {
        if (this.labelBg)   this.labelBg.remove();
        if (this.labelText) this.labelText.remove();
        this.unselect();
        this.polygonPath.remove();
        if (this.orderDisplay) this.orderDisplay.remove();

        // unlink all bound lines
        let lines = this.segmenter.lines.filter(
            (l) => l.region && l.region.id == this.id,
        );
        lines.forEach((l) => l.update(undefined, undefined, null, undefined));

        this.segmenter.regions.splice(
            this.segmenter.regions.findIndex((e) => e.id == this.id),
            1,
        );
    }

    delete() {
        this.remove();
    }

    /**
     * True until the region has been persisted and given a pk by the backend.
     * Rendered differently so an unsaved region can't be mistaken for a saved one.
     */
    isUnsaved() {
        return (
            this.segmenter.idField &&
            this.context &&
            this.context[this.segmenter.idField] == null
        );
    }

    /**
     * Dash the outline of a region that has no pk yet.
     */
    refreshSavedState() {
        this.polygonPath.dashArray = this.isUnsaved()
            ? this.segmenter.newUiEnabled
                ? [10, 6] // screen pixels: the outline doesn't scale (see constructor)
                : [10 / this.segmenter.getRatio(), 6 / this.segmenter.getRatio()]
            : null;
    }

    refresh() {
        this.color = this.segmenter.regionColors[this.type || "None"] || "#808080";
        this.tooltipText = this.type;
        this.polygonPath.strokeColor = this.color;
        this.refreshSavedState();
        this.polygonPath.fillColor =
            this.segmenter.mode == "regions" ? this.color : null;
        this.polygonPath.selectedColor = this.segmenter.shadeColor(
            this.color,
            -50,
        );
        const b2 = this.polygonPath.bounds;
        const p2 = 4 / this.segmenter.scale;
        const fs2 = 15 / this.segmenter.scale;

        // update text content & style
        this.labelText.content = this.type;
        this.labelText.fontSize = fs2;
        this.labelText.fillColor = contrastingBW(this.color);

        // remeasure and reposition
        const tb2 = this.labelText.bounds;
        this.labelBg.fillColor = this.color;
        this.labelBg.size = new Size(tb2.width + p2 * 2, tb2.height + p2 * 2);
        this.labelBg.point = new Point(
            b2.x - p2,
            b2.y - tb2.height - p2 * 2
        );

        const center2 = this.labelBg.bounds.center;
        this.labelText.point = new Point(
            center2.x,
            center2.y + fs2 / 3
        );
        const on = this.segmenter.showRegionLabels;
        this.labelBg.visible = on;
        this.labelText.visible = on;
    }

    get() {
        return {
            id: this.id,
            box: this.polygon.slice(), // copy
            type: this.type,
            context: this.context,
        };
    }
}

class SegmenterLine {
    constructor(
        order,
        baseline,
        mask,
        region,
        textDirection,
        type,
        context,
        segmenter_,
    ) {
        this.id = generateUniqueId();
        this.order = order;
        this.segmenter = segmenter_;
        this.mask = mask;
        this.region = region;
        this.context = context;
        this.selected = false;
        this.textDirection = textDirection || "lr";
        this.type = type;
        this.directionHint = null;
        this.hintColor = this.directionColor();

        if (baseline) {
            if (baseline.segments) {
                // already a paperjs.Path
                this.baselinePath = baseline;
            } else {
                this.baseline = baseline.map((pt) => [
                    Math.round(pt[0]),
                    Math.round(pt[1]),
                ]);
                this.baselinePath = new Path({
                    strokeColor: this.segmenter.baselinesColor,
                    // strokeWidth: 5/this.segmenter.getRatio(),
                    strokeCap: "butt",
                    selectedColor: "black",
                    opacity: 0.5,
                    segments: this.baseline,
                    selected: false,
                    visible: true,
                });
            }
        } else {
            // No baseline !
            this.baseline = null;
        }

        if (this.mask) {
            this.makeMaskPath();
        } else {
            this.maskPath = null;
        }

        this.tooltipText = this.type;
        let tooltipTarget =
            this.baseline !== null ? this.baselinePath : this.maskPath;
        this.segmenter.attachTooltip(this, tooltipTarget);

        this.refresh();
    }

    refresh() {
        this.tooltipText = this.type;
        this.hintColor = this.directionColor();
        this.showOrdering();
        this.showDirection();
        if (this.baselinePath && this.segmenter.newUiEnabled) {
            // in screen pixels, the same at every zoom: a width from the zoom
            // left each line as thick as the zoom it was last edited at
            this.baselinePath.strokeScaling = false;
            // 0.75: on a 2x screen, 1.5 device pixels (fainter on a 1x one)
            this.baselinePath.strokeWidth = this.segmenter.wideLineStrokes ? 2 : 0.75;
            this.baselinePath.opacity = 1;
            this.baselinePath.selectedColor = BASELINE_HANDLE_COLOR;
            this.baselinePath._drawSelected = drawSquareHandles;
        } else if (this.baselinePath) {
            if (this.segmenter.wideLineStrokes) {
                this.baselinePath.strokeWidth = 5 / this.segmenter.getRatio();
            } else {
                this.baselinePath.strokeWidth = 1;
            }
        }
        if (this.directionHint) {
            if (this.segmenter.showDirectionHint) {
                this.directionHint.visible = true;
                this.directionHint.strokeColor = this.hintColor;
            } else {
                this.directionHint.visible = false;
            }
        }
    }

    getMaskColor() {
        return this.order % 2
            ? this.segmenter.evenMasksColor
            : this.segmenter.oddMasksColor;
    }

    /*
     * How the mask looks: in the new UI a purple outline, filled when its line
     * is selected; before, a translucent fill, darker when selected.
     */
    maskStyle(selected) {
        if (!this.segmenter.newUiEnabled) {
            return {
                opacity: 0.2,
                selectedColor: "black",
                fillColor: selected
                    ? this.segmenter.shadeColor(this.getMaskColor(), -50)
                    : this.getMaskColor(),
            };
        }
        return {
            opacity: 1,
            strokeColor: withAlpha(MASK_COLOR, MASK_STROKE_ALPHA),
            strokeWidth: selected ? 2 : 1.5,
            strokeScaling: false,
            fillColor: withAlpha(MASK_COLOR, selected ? MASK_FILL_ALPHA : MASK_HIT_ALPHA),
            selectedColor: MASK_HANDLE_COLOR,
        };
    }

    makeMaskPath() {
        this.maskPath = new Path({
            closed: true,
            ...this.maskStyle(false),
            visible:
                (this.baseline && this.baseline.length == 0) ||
                this.segmenter.showMasks,
            // new UI: a read-only overlay until its line is selected
            locked: !this.segmenter.masksEditable(this),
            segments: this.mask,
        });
        if (this.segmenter.newUiEnabled) this.maskPath._drawSelected = drawRoundHandles;
        // too resource intensive :(
        // if (this.mask.length > this.segmenter.maxSegments) this.maskPath.simplify();
    }

    select() {
        if (this.selected) return;
        if (this.maskPath && this.maskPath.visible) {
            // new UI: a selected line's mask is edited with its baseline
            this.maskPath.locked = false;
            this.maskPath.selected = true;
            this.maskPath.set(this.maskStyle(true));
            this.maskPath.bringToFront();
        }
        if (
            this.baselinePath &&
            (!this.segmenter.newUiEnabled || this.segmenter.mode !== "regions")
        ) {
            this.baselinePath.selected = true;
            this.baselinePath.bringToFront();
            this.baselinePath.strokeColor = this.segmenter.newUiEnabled
                ? BASELINE_SELECTED_COLOR
                : this.segmenter.shadeColor(this.segmenter.baselinesColor, -50);
        }
        this.segmenter.addToSelection(this);
        this.selected = true;
        if (this.orderDisplay) this.orderDisplay.bringToFront();
    }

    unselect() {
        if (!this.selected) return;
        // also unselects any selected segments
        if (this.maskPath) {
            this.maskPath.selected = false;
            this.maskPath.set(this.maskStyle(false));
            for (let i = 0; i < this.maskPath.segments.length; i++) {
                if (this.maskPath.segments[i].point.selected) {
                    this.segmenter.removeFromSelection(
                        this.maskPath.segments[i],
                    );
                }
            }
        }
        if (this.baselinePath) {
            this.baselinePath.selected = false;
            this.baselinePath.strokeColor = this.segmenter.baselinesColor;
            for (let i = 0; i < this.baselinePath.segments; i++) {
                this.segmenter.removeFromSelection(
                    this.baselinePath.segments[i],
                );
            }
        }
        this.segmenter.removeFromSelection(this);
        this.selected = false;
        // new UI: back to a read-only overlay
        if (this.maskPath) this.maskPath.locked = !this.segmenter.masksEditable(this);
    }

    toggleSelect() {
        if (this.selected) this.unselect();
        else this.select();
    }

    update(baseline, mask, region, order) {
        if (baseline && baseline.length) {
            this.baseline = baseline;
            if (baseline.length == this.baselinePath.segments.length) {
                // make sure to keep selection
                for (let i in this.baseline) {
                    this.baselinePath.segments[i].point = this.baseline[i];
                }
            } else {
                this.baselinePath.removeSegments();
                this.baselinePath.addSegments(baseline);
            }
            /* this.baselinePath.strokeWidth = 5/this.segmenter.getRatio();
             * this.segmenter.bindLineEvents(this); */
        }
        if (mask && mask.length) {
            if (!this.maskPath) {
                this.makeMaskPath();
            }
            this.mask = mask;
            if (mask.length == this.maskPath.segments.length) {
                // make sure to keep selection
                for (let i in this.mask) {
                    this.maskPath.segments[i].point = this.mask[i];
                }
            } else {
                this.maskPath.removeSegments();
                this.maskPath.addSegments(mask);
            }
            // this.segmenter.bindMaskEvents(this);
        }
        if (region !== undefined) {
            this.region = region;
        }
        if (order != undefined) {
            this.order = order;
            if (this.orderDisplay) {
                let text = this.orderDisplay.children[2];
                text.content = this.order + 1;
            }
        }
        this.refresh();
    }

    updateDataFromCanvas() {
        let previous = { baseline: this.baseline, mask: this.mask };
        if (this.baselinePath) {
            this.baselinePath.reduce(); // removes unnecessary segments
            this.baseline = this.baselinePath.segments.map((s) => [
                Math.round(s.point.x),
                Math.round(s.point.y),
            ]);
        }
        if (this.maskPath) {
            this.maskPath.reduce();
            this.mask = this.maskPath.segments.map((s) => [
                Math.round(s.point.x),
                Math.round(s.point.y),
            ]);
        }

        if (
            !polyEq(previous.baseline, this.baseline) ||
            !polyEq(previous.mask, this.mask)
        ) {
            this.segmenter.addToUpdateQueue({ lines: [this] });
        }
    }

    extend(point) {
        // make sure the point is inside img boundaries
        this.segmenter.movePointInView(point, { x: 0, y: 0 });
        return this.baselinePath.add(point);
    }

    remove() {
        this.unselect();
        if (this.baselinePath) this.baselinePath.remove();
        if (this.maskPath) this.maskPath.remove();
        if (this.directionHint) this.directionHint.remove();
        if (this.orderDisplay) this.orderDisplay.remove();

        this.segmenter.lines.splice(
            this.segmenter.lines.findIndex((e) => e.id == this.id),
            1,
        );
    }

    delete() {
        this.remove();
    }

    reverse() {
        if (this.baselinePath) {
            this.baselinePath.reverse();
            this.refresh();
            this.updateDataFromCanvas();
        }
    }

    /**
     * New UI line number: a white badge with the number centred in it; its
     * outline ring takes the colour of the line's region (neutral without one).
     * Same children as the legacy display: [ring, disc, text].
     */
    createOrderBadge(anchor) {
        const ratio = this.segmenter.getRatio();
        this.segmenter.orderingLayer.activate();
        const ring = new Shape.Circle(anchor, 11 / ratio);
        const disc = new Shape.Circle(anchor, 9.5 / ratio);
        disc.fillColor = "white";
        const text = new PointText({
            point: anchor,
            content: parseInt(this.order) + 1,
            fillColor: "#18181b",
            fontFamily: "Noto Sans, sans-serif",
            fontWeight: 600,
            fontSize: 10 / ratio,
            justification: "center",
        });
        this.orderDisplay = new Group({ children: [ring, disc, text] });
        this.placeOrderBadge(anchor);
    }

    placeOrderBadge(anchor) {
        const [ring, disc, text] = this.orderDisplay.children;
        ring.position = anchor;
        disc.position = anchor;
        ring.fillColor = this.region ? this.region.color : "#71717a";
        // text is drawn from its baseline: digits are ~0.7em tall, so a baseline
        // 0.35em below the anchor centres them (bounds-centring sits too high)
        text.point = new Point(anchor.x, anchor.y + text.fontSize * 0.35);
    }

    createOrderDisplay(anchor) {
        if (this.segmenter.newUiEnabled) return this.createOrderBadge(anchor);
        let offset = 10,
            circle,
            text,
            region;
        this.segmenter.orderingLayer.activate();
        circle = new Shape.Circle(anchor, offset);
        circle.fillColor = "yellow";
        circle.strokeColor = "black";
        text = new PointText(anchor);
        text.fillColor = "black";
        text.fontSize = offset;
        text.fontWeight = "bold";
        text.justification = "center";
        text.content = parseInt(this.order) + 1;

        // adds the region hint
        region = new Shape.Circle(
            {
                x: anchor.x + 5,
                y: anchor.y,
            },
            offset,
        );
        if (this.region) region.fillColor = this.region.color;
        else region.fillColor = "transparent";
        region.strokeColor = "black";
        region.strokeWidth = 1;

        this.orderDisplay = new Group({
            children: [region, circle, text],
        });
        this.orderDisplay.scale(1 / this.segmenter.getRatio());
        // Note: for some reason we need to reposition it after scaling
        // todo: investigate why
        text.position = anchor;
    }

    showOrdering() {
        let anchorPath = this.baselinePath ? this.baselinePath : this.maskPath;
        let anchor =
            this.textDirection == "lr"
                ? anchorPath.firstSegment.point
                : anchorPath.lastSegment.point;

        if (!this.orderDisplay) {
            // create it if it does not already exists
            this.createOrderDisplay(anchor);
        } else if (this.segmenter.newUiEnabled) {
            this.orderDisplay.children[2].content = parseInt(this.order) + 1;
            this.placeOrderBadge(anchor);
        } else {
            // update
            let region = this.orderDisplay.children[0],
                circle = this.orderDisplay.children[1],
                text = this.orderDisplay.children[2];
            circle.position = anchor;
            text.position = anchor;
            text.content = parseInt(this.order) + 1;
            region.position = {
                x: anchor.x + 5 / this.segmenter.getRatio(),
                y: anchor.y,
            };
            if (this.region) region.fillColor = this.region.color;
            else region.fillColor = "transparent";
        }
    }

    /*
     * The bar at the start of the line: in the new UI the baseline's colour,
     * before, a colour per line type.
     */
    directionColor() {
        if (this.segmenter.newUiEnabled) return BASELINE_COLOR;
        return this.segmenter.directionHintColors[this.type || "None"];
    }

    createDirectionHint() {
        this.directionHint = new Path({
            visible: true,
            strokeWidth: Math.max(2, 4 / this.segmenter.getRatio()),
            opacity: 0.5,
            strokeColor: this.hintColor,
            // new UI: screen pixels, as the baseline's
            ...(this.segmenter.newUiEnabled
                ? { strokeScaling: false, strokeWidth: 4, opacity: 1 }
                : {}),
        });
        this.segmenter.dirHintsGroup.addChild(this.directionHint);
    }

    showDirection() {
        // shows an orthogonal segment at the start of the line, length depends on line height
        if (this.baselinePath && this.baselinePath.segments.length > 1) {
            this.segmenter.linesLayer.activate();
            if (this.directionHint === null) {
                this.createDirectionHint();
            }
            let anchor;
            if (this.textDirection == "lr") {
                anchor = this.baselinePath.firstSegment;
            } else {
                anchor = this.baselinePath.lastSegment;
            }
            let vector = this.baselinePath.getNormalAt(
                this.baselinePath.getOffsetOf(anchor.point),
            );
            if (vector) {
                vector.length = this.getLineHeight() / 2;
                this.directionHint.sendToBack();
                this.directionHint.segments = [
                    anchor.point.subtract(vector),
                    anchor.point.add(vector),
                ];
            }
        }
    }

    getLineHeight() {
        if (this.maskPath) {
            // area implementation
            if (this.baselinePath) {
                return Math.round(
                    Math.abs(this.maskPath.area) / this.baselinePath.length,
                );
            } else {
                return this.maskPath.bounds.height; // weird results for skewed lines
            }
        } else {
            return this.segmenter.getAverageLineHeight();
        }
    }

    get() {
        return {
            id: this.id,
            context: this.context,
            baseline: (this.baseline && this.baseline.slice()) || null,
            mask: (this.mask && this.mask.slice()) || null,
            region: (this.region && this.region.get()) || null,
            type: this.type,
        };
    }
}

export class Segmenter {
    constructor(
        image,
        {
            lengthThreshold = 10,
            regionAreaThreshold = 20,
            // scale = real coordinates to image coordinates
            // for example if drawing on a 1000px wide thumbnail for a 'real' 3000px wide image,
            // the scale would be 1/3, the container (DOM) width is irrelevant here.
            scale = 1,
            delayInit = false,
            disableShortcuts = false,

            baselinesColor = null,
            directionHintColors = null,
            regionColors = null,

            regionTypes = [
                "Title",
                "Main",
                "Marginal",
                "Illustration",
                "Numbering",
            ],
            lineTypes = ["Main", "Interlinear"],
            wideLineStrokes = true,
            // todo: choose keyboard shortcuts

            inactiveLayerOpacity = 0.5,
            maxSegments = 50,
            // when creating a line, which direction should it take.
            defaultTextDirection = "lr",
            // field to store and reuse in output from loaded data
            // can be set to null to disable behavior
            idField = "id",
            // whether or not we are using the new UI
            newUiEnabled = false,
            // the new UI segmentation toolbar ref, for click handlers
            toolbar = null,
            // detachable segmentation toolbar ref, for click handlers
            detachableToolbar = null,
            // the new UI type select dropdown, for click handlers
            toolbarSubmenuIds = [],
            // the active tool from state, see editor/store/globalTools for info
            activeTool = "",
            // callback function (Vuex action) to set the active tool on state
            setActiveTool = () => {},
            // new UI: pan the stage from a native mouse event (select tool on empty space)
            startPan = () => {},
        } = {},
    ) {
        this.loaded = false;
        this.img = image;
        this.mode = "lines"; // | 'regions'
        this.showRegionLabels = false;
        this.lines = [];
        this.regions = [];

        this.regionTypes = ["None"].concat(regionTypes);
        this.lineTypes = ["None"].concat(lineTypes);

        this.selection = { lines: [], segments: [], regions: [] };
        this.defaultTextDirection = defaultTextDirection;

        this.scale = scale;
        this.canvas = document.createElement("canvas");
        this.canvas.style.position = "absolute";
        this.canvas.style.top = 0;
        this.canvas.style.left = 0;

        /** New UI */
        this.newUiEnabled = newUiEnabled;
        this.startPan = startPan;
        this.toolbar = toolbar;
        this.detachableToolbar = detachableToolbar;
        this.toolbarSubmenuIds = toolbarSubmenuIds;
        this.activeTool = activeTool;
        this.setActiveTool = setActiveTool;
        this.isDrawing = false;
        /** end New UI */

        // paper.js helpers
        this.inactiveLayerOpacity = inactiveLayerOpacity;
        this.linesLayer = this.regionsLayer = this.orderingLayer = null;
        this.regionsGroup = null;

        this.idField = idField;
        this.disableShortcuts = disableShortcuts;

        // create a dummy tag for event bindings
        this.events = document.createElement("div");
        this.events.setAttribute("id", "baseline-editor-events");
        document.body.appendChild(this.events);

        // this.raster = null;
        this.img.parentNode.insertBefore(this.canvas, this.img);

        this.baselinesColor = baselinesColor;
        /* this.evenMasksColor=baselinesColor;
         * this.evenMasksColor=evenMasksColor;
         * this.oddMasksColor=oddMasksColor; */
        this.directionHintColors = directionHintColors || {};
        this.regionColors = regionColors || {};
        this.maxSegments = maxSegments;

        // the minimal length in pixels below which the line will be removed automatically
        this.lengthThreshold = lengthThreshold;
        this.regionAreaThreshold = regionAreaThreshold;
        // new UI: lines mode shows the masks too, as a read-only overlay
        this.showMasks = newUiEnabled;
        this.showLineNumbers = false;
        // new UI: lines, masks and regions hidden, to see the image alone
        this.shapesHidden = false;
        this.showDirectionHint = true;
        this.wideLineStrokes = wideLineStrokes;

        this.selecting = null;
        this.splitting = false;
        this.copy = null;

        this.tooltip = document.getElementById("info-tooltip");

        if (!this.newUiEnabled) {
            // menu btns
            this.toggleMasksBtn = document.getElementById("be-toggle-masks");
            this.toggleLineModeBtn = document.getElementById(
                "be-toggle-line-mode",
            );
            this.toggleOrderingBtn = document.getElementById("be-toggle-order");
            this.toggleRegionModeBtn =
                document.getElementById("be-toggle-regions");
            this.splitBtn = document.getElementById("be-split-lines");

            // contextual btns
            this.deletePointBtn = document.getElementById("be-delete-point");
            this.deleteSelectionBtn = document.getElementById(
                "be-delete-selection",
            );
            this.mergeBtn = document.getElementById("be-merge-selection");
            this.reverseBtn = document.getElementById("be-reverse-selection");
            this.linkRegionBtn = document.getElementById("be-link-region");
            this.unlinkRegionBtn = document.getElementById("be-unlink-region");
            this.setTypeBtn = document.getElementById("be-set-type");

            // editor settings;
            this.baselinesColorInput = document.getElementById("be-bl-color");
            this.evenMasksColorInput =
                document.getElementById("be-even-mask-color");
            this.oddMasksColorInput =
                document.getElementById("be-odd-mask-color");
            this.dirHintColorInputs = [];
            for (let index in this.lineTypes) {
                this.dirHintColorInputs.push(
                    document.getElementById("be-dir-color-" + index),
                );
            }
            this.regionColorInputs = [];
            for (let index in this.regionTypes) {
                this.regionColorInputs.push(
                    document.getElementById("be-reg-color-" + index),
                );
            }

            // create a menu for the context buttons
            this.contextMenu = document.getElementById("context-menu");
            if (!this.contextMenu) {
                document.createElement("div");
                this.contextMenu.id = "context-menu";
            }
            if (this.linkRegionBtn)
                this.contextMenu.appendChild(this.linkRegionBtn);
            if (this.unlinkRegionBtn)
                this.contextMenu.appendChild(this.unlinkRegionBtn);
            if (this.mergeBtn) this.contextMenu.appendChild(this.mergeBtn);
            if (this.reverseBtn) this.contextMenu.appendChild(this.reverseBtn);
            if (this.setTypeBtn) this.contextMenu.appendChild(this.setTypeBtn);
            if (this.deletePointBtn)
                this.contextMenu.appendChild(this.deletePointBtn);
            if (this.deleteSelectionBtn)
                this.contextMenu.appendChild(this.deleteSelectionBtn);

            this.createTypeSelects();
            this.bindButtons();
        } else {
            this.bindGlobalEvents();
        }
        // init paperjs
        if (!delayInit) {
            this.init();
        }
    }

    reset() {
        this.empty();
    }

    /**
     * Call when the editor is closed: paper.js has only one global view, so
     * a closed editor must not react on events anymore.
     */
    destroy() {
        this.destroyed = true;
        this.globalEvents.abort();
        this.events.remove();
        if (this.loaded) {
            this.tool.remove();
            this.regionsLayer.project.remove();
        }
    }

    deleteSelection() {
        this.trigger("baseline-editor:delete", {
            lines: this.selection.lines.map((l) => l.get()),
            regions: this.selection.regions.map((r) => r.get()),
        });

        // optimisticaly removes everything
        for (let i = this.selection.lines.length - 1; i >= 0; i--) {
            this.selection.lines[i].delete();
        }
        for (let i = this.selection.regions.length - 1; i >= 0; i--) {
            this.selection.regions[i].delete();
        }
        if (!this.newUiEnabled) {
            this.showContextMenu();
        }
    }

    deleteSelectedSegments() {
        for (let i = this.selection.segments.length - 1; i >= 0; i--) {
            let segment = this.selection.segments[i];
            if (
                segment.path &&
                ((segment.path.closed && segment.path.segments.length > 3) ||
                    segment.path.segments.length > 2)
            ) {
                this.selection.segments[i].remove();
                this.selection.segments.pop();
            }
        }

        // using the fact that selecting a segment also selects its line/region
        for (let i = 0; i < this.selection.lines.length; i++) {
            this.selection.lines[i].updateDataFromCanvas();
        }

        for (let i = 0; i < this.selection.regions.length; i++) {
            this.selection.regions[i].updateDataFromCanvas();
        }

        if (this.newUiEnabled) {
            // those a path couldn't lose stay, unpicked
            this.clearPoints();
        } else {
            this.showContextMenu();
        }
    }

    bindButtons() {
        this.deleteSelectionBtn.addEventListener(
            "click",
            function (_event) {
                this.deleteSelection();
            }.bind(this),
        );

        this.deletePointBtn.addEventListener(
            "click",
            function () {
                this.deleteSelectedSegments();
            }.bind(this),
        );

        if (this.toggleRegionModeBtn)
            this.toggleRegionModeBtn.addEventListener(
                "click",
                function (_event) {
                    this.toggleRegionMode();
                }.bind(this),
            );

        if (this.toggleMasksBtn) {
            this.toggleMasksBtn.addEventListener(
                "click",
                function (_event) {
                    this.toggleMasks();
                }.bind(this),
            );
        }
        if (this.toggleLineModeBtn) {
            this.toggleLineModeBtn.addEventListener(
                "click",
                function (_event) {
                    this.toggleLineMode();
                }.bind(this),
            );
        }

        if (this.splitBtn)
            this.splitBtn.addEventListener(
                "click",
                function (_event) {
                    this.splitting = !this.splitting;
                    this.splitBtn.classList.toggle("btn-warning");
                    this.splitBtn.classList.toggle("btn-success");
                    this.setCursor();
                }.bind(this),
            );
        if (this.mergeBtn)
            this.mergeBtn.addEventListener(
                "click",
                function (_event) {
                    this.mergeSelection();
                }.bind(this),
            );
        if (this.linkRegionBtn)
            this.linkRegionBtn.addEventListener(
                "click",
                function (_event) {
                    this.linkSelection();
                }.bind(this),
            );
        if (this.unlinkRegionBtn)
            this.unlinkRegionBtn.addEventListener(
                "click",
                function (_event) {
                    this.unlinkSelection();
                }.bind(this),
            );
        if (this.reverseBtn)
            this.reverseBtn.addEventListener(
                "click",
                function (_event) {
                    this.reverseSelection();
                }.bind(this),
            );
        if (this.setTypeBtn)
            this.setTypeBtn.addEventListener(
                "click",
                function (_event) {
                    this.showTypeSelect();
                }.bind(this),
            );
        if (this.toggleOrderingBtn)
            this.toggleOrderingBtn.addEventListener(
                "click",
                function (_ev) {
                    this.toggleOrdering();
                }.bind(this),
            );

        // colors
        if (this.baselinesColorInput)
            this.baselinesColorInput.addEventListener(
                "change",
                function (ev) {
                    this.baselinesColor = ev.target.value;
                    this.linesGroup.strokeColor = ev.target.value;
                    this.trigger("baseline-editor:settings", {
                        name: "color-baselines",
                        value: ev.target.value,
                    });
                }.bind(this),
            );

        if (this.dirHintColorInputs) {
            for (let index in this.dirHintColorInputs) {
                let input = this.dirHintColorInputs[index];
                if (input) {
                    input.addEventListener(
                        "change",
                        function (ev) {
                            let type = this.lineTypes[index];
                            this.directionHintColors[type] = ev.target.value;
                            if (type == "None") type = null; // switch to null for comparison
                            for (let index in this.lines) {
                                let line = this.lines[index];
                                if (line.type == type) {
                                    line.refresh();
                                }
                            }
                            this.trigger("baseline-editor:settings", {
                                name: "color-directions",
                                value: this.directionHintColors,
                            });
                        }.bind(this),
                    );
                }
            }
        }
        if (this.regionColorInputs) {
            for (let index in this.regionColorInputs) {
                let input = this.regionColorInputs[index];
                if (input) {
                    input.addEventListener(
                        "change",
                        function (ev) {
                            let type = this.regionTypes[index];
                            this.regionColors[type] = ev.target.value;
                            if (type == "None") type = null; // switch to null for comparison
                            for (let index in this.regions) {
                                let region = this.regions[index];
                                if (region.type == type) {
                                    region.refresh();
                                }
                            }
                            this.trigger("baseline-editor:settings", {
                                name: "color-regions",
                                value: this.regionColors,
                            });
                        }.bind(this),
                    );
                }
            }
        }
        this.bindGlobalEvents();
    }
    bindGlobalEvents() {
        // used by destroy() to remove the listeners
        this.globalEvents = new AbortController();
        const { signal } = this.globalEvents;

        document.addEventListener(
            "keydown",
            function (event) {
                if (this.disableShortcuts) return;
                const { ctrlKey, key } = event;
                switch (key.toLowerCase()) {
                    case "delete":
                        // delete points or entire selection
                        // (new UI: picked points go first)
                        if (
                            ctrlKey ||
                            (this.newUiEnabled && this.selection.segments.length)
                        ) {
                            this.deleteSelectedSegments();
                        } else {
                            this.deleteSelection();
                        }
                        break;
                    case "escape":
                        // clear selection
                        this.purgeSelection();
                        break;
                    case "a":
                        if (ctrlKey) {
                            // select all
                            event.preventDefault();
                            event.stopPropagation();
                            if (["lines", "masks"].includes(this.mode)) {
                                for (let i in this.lines)
                                    this.lines[i].select();
                            } else if (this.mode == "regions") {
                                for (let i in this.regions)
                                    if (!this.regions[i].locked)
                                        this.regions[i].select();
                            }
                        } else if (this.newUiEnabled) {
                            console.log(this.activeTool);
                            if (this.mode === "lines") {
                                // add lines
                                this.setActiveTool(
                                    this.activeTool === "add-lines"
                                        ? "select"
                                        : "add-lines",
                                );
                            } else if (this.mode === "regions") {
                                // add regions
                                this.setActiveTool(
                                    this.activeTool === "add-regions"
                                        ? "select"
                                        : "add-regions",
                                );
                            }
                        }
                        break;
                    case "c":
                        // activate cutting tool
                        if (this.newUiEnabled) {
                            this.setActiveTool(
                                this.activeTool === "cut" ? "select" : "cut",
                            );
                        } else {
                            this.splitting = !this.splitting;
                            if (this.splitBtn) {
                                this.splitBtn.classList.toggle("btn-warning");
                                this.splitBtn.classList.toggle("btn-success");
                            }
                            this.setCursor();
                        }
                        break;
                    case "i":
                        // reverse direction of selected lines
                        this.reverseSelection();
                        break;
                    case "j":
                        // join selected lines
                        this.mergeSelection();
                        break;
                    case "l":
                        if (this.newUiEnabled) {
                            // lines mode
                            this.setMode("lines");
                        } else {
                            // toggle line numbers overlay
                            this.toggleOrdering();
                        }
                        break;
                    case "m":
                        // new UI: masks are edited in lines mode
                        if (this.newUiEnabled) {
                            this.setMode("lines");
                        } else {
                            this.toggleLineMode();
                        }
                        break;
                    case "h":
                        // show or hide the lines, masks and regions
                        if (this.newUiEnabled) {
                            this.setShapesHidden(!this.shapesHidden);
                        }
                        break;
                    case "n":
                        // toggle line numbers overlay
                        if (this.newUiEnabled) {
                            this.setOrdering(!this.showLineNumbers);
                        }
                        break;
                    case "r":
                        // regions mode
                        if (this.newUiEnabled) {
                            this.setMode("regions");
                        } else {
                            this.toggleRegionMode();
                        }
                        break;
                    case "t":
                        // open type select options
                        if (!this.newUiEnabled) {
                            this.showTypeSelect();
                            event.preventDefault(); // avoid selecting an option starting with T
                        }
                        break;
                    case "u":
                        // unlink selected lines from region
                        this.unlinkSelection();
                        break;
                    case "y":
                        // link selected lines to background region
                        this.linkSelection();
                        break;
                    default:
                        break;
                }
                // Attempt to duplicate content...
                // } else if (event.keyCode == 67 && event.ctrlKey) {  // Ctrl+C
                //     this.copy = this.selection.map(a => [
                //         a.baselinePath.exportJSON({asString: false})[1].segments,
                //         a.maskPath.exportJSON({asString: false})[1].segments
                //     ]);
                // } else if (event.keyCode == 86 && event.ctrlKey) {  // Ctrl+V
                //     if (this.copy && this.copy.length) {
                //         var vector, lastPt, beforeLastPt;
                //         if (this.lines.length >= 2) {
                //             lastPt = this.lines[this.lines.length - 1]
                //                 .baselinePath.segments[0].point;
                //             beforeLastPt = this.lines[this.lines.length - 2]
                //                 .baselinePath.segments[0].point;
                //             vector = new Point(lastPt - beforeLastPt);
                //         } else {
                //             vector = { x: 0, y: 30 };
                //         }

                //         for (let i in this.copy) {
                //             let newLine = this.createLine(this.copy[i][0], this.copy[i][1]);
                //             newLine.changed = true;
                //             if (lastPt) {
                //                 let newLastPt = this.lines[this.lines.length - 1]
                //                     .baselinePath.segments[0].point;
                //                 vector = new Point(
                //                     (newLastPt.x - newLine.baseline[0][0]) + vector.x,
                //                     (newLastPt.y - newLine.baseline[0][1]) + vector.y
                //                 );
                //             }
                //             newLine.baselinePath.translate(vector);
                //             newLine.maskPath.translate(vector);
                //         }
                //     }
            }.bind(this),
            { signal },
        );

        document.addEventListener(
            "mousedown",
            function (event) {
                // special handling for menus inside toolbar, since they are poppers
                // and we can't use their refs directly
                let isInToolbarSubmenu = false;
                if (this.newUiEnabled) {
                    // menu item clicks could be span or button, depending on where clicked
                    if (event.target.nodeName === "SPAN") {
                        isInToolbarSubmenu = this.toolbarSubmenuIds.includes(
                            // ul#id > li > button > span
                            event.target.parentNode?.parentNode?.parentNode?.id,
                        );
                    } else if (event.target.nodeName === "BUTTON") {
                        isInToolbarSubmenu = this.toolbarSubmenuIds.includes(
                            // ul#id > li > button
                            event.target.parentNode?.parentNode?.id,
                        );
                    }
                }
                if (
                    event.target != this.canvas &&
                    !this.contextMenu?.contains(event.target) &&
                    // new UI: the right-click menu acts on the selection
                    !event.target.closest?.(".escr-seg-context-menu") &&
                    !this.toolbar?.contains(event.target) &&
                    !(
                        this.newUiEnabled &&
                        this.detachableToolbar?.contains(event.target)
                    ) &&
                    !(this.newUiEnabled && isInToolbarSubmenu)
                ) {
                    this.purgeSelection();
                }
            }.bind(this),
            { signal },
        );

        if (this.newUiEnabled) {
            // custom event for live color changing after form save; must be on document so
            // modal can send event
            document.addEventListener(
                "baseline-editor:ontology-colors",
                ((ev) => {
                    let { category, colors } = ev.detail;
                    if (category === "color-regions") {
                        this.regionColors = colors;
                        for (let index in this.regions) {
                            this.regions[index].refresh();
                        }
                    } else if (category === "color-directions") {
                        this.directionHintColors = colors;
                        for (let index in this.lines) {
                            this.lines[index].refresh();
                        }
                    }
                }).bind(this),
                { signal },
            );
        }
    }

    init() {
        if (this.destroyed) return;
        paper.settings.handleSize = 10;
        paper.settings.hitTolerance = 0; // Note: doesn't work?
        paper.install(window);
        paper.setup(this.canvas);

        // paper finds the target of item mouse events with a zero tolerance, so a
        // thin baseline or border can only be grabbed exactly on its stroke: the new
        // UI gives every item a margin of a few screen pixels instead
        const project = paper.project;
        const projectHitTest = project.hitTest;
        project.hitTest = (point, options) => {
            if (
                this.newUiEnabled &&
                options &&
                options.tolerance === 0 &&
                options.fill &&
                options.stroke &&
                !options.segments
            ) {
                options = { ...options, tolerance: HIT_TOLERANCE / this.getRatio() };
                // the selection takes the clicks inside its own area, even where
                // another line or region lies on top of it; with Shift held the
                // top item does, so it can be added to the selection
                if (!this.pointerShift) {
                    const hit = this.hitSelected(point, options);
                    if (hit) return hit;
                }
            }
            return projectHitTest.call(project, point, options);
        };
        // paper's hit test doesn't see the event: keep its Shift key at hand
        this.pointerShift = false;
        const keepShift = (event) => {
            this.pointerShift = event.shiftKey;
        };
        ["mousedown", "mousemove", "mouseup"].forEach((type) =>
            this.canvas.addEventListener(type, keepShift, true),
        );
        if (this.newUiEnabled) {
            // the cursor follows the pointer (not while a drag sets its own) and
            // the modifier keys, pressed or released without moving
            this.lastPointer = null;
            this.canvas.addEventListener("mousemove", (event) => {
                this.lastPointer = event;
                if (!event.buttons) this.refreshCursor();
            });
            this.canvas.addEventListener("mouseleave", () => {
                this.lastPointer = null;
            });
            this.bindModifierKeys();
        }

        // setup outbound events
        this.updateQueue = { lines: [], regions: [] };
        paper.view.onFrame = function (_ev) {
            this.consumeUpdateQueue();
        }.bind(this);

        this.regionsGroup = new paper.Group();
        this.linesGroup = new paper.Group();
        this.evenMasksGroup = new paper.Group();
        this.oddMasksGroup = new paper.Group();
        this.dirHintsGroup = new paper.Group();

        this.lastSelectedLineType = null;
        this.lastSelectedRegionType = null;

        this.linesLayer = paper.project.activeLayer;
        this.regionsLayer = new paper.Layer();
        this.orderingLayer = new paper.Layer();
        this.orderingLayer.visible = this.showLineNumbers;
        if (this.mode == "lines") {
            this.evenMasksGroup.bringToFront();
            this.oddMasksGroup.bringToFront();
            this.linesGroup.bringToFront();
            this.regionsLayer.opacity = this.inactiveLayerOpacity;
        } else if (this.mode == "regions") {
            this.regionsGroup.bringToFront();
            this.linesLayer.opacity = this.inactiveLayerOpacity;
        }
        if (this.showLineNumbers) {
            this.orderingLayer.bringToFront();
        }

        // make sure we capture clicks before the img
        this.canvas.style.zIndex = this.img.style.zIndex + 1;

        var bounds = this.img.getBoundingClientRect();
        // Note: need to cast to int to deal with a floating display bug in paper.js on some systems
        var boundsWidth = parseInt(bounds.width);
        var boundsHeight = parseInt(bounds.height);
        this.canvas.width = boundsWidth;
        this.canvas.height = boundsHeight;

        this.refresh();

        var tool = new Tool();
        this.setColors(this.img);
        this.setCursor();

        // this.raster = new Raster(this.img);
        // Note: this seems to slow down everything significantly
        // this.raster.position = view.center;
        // this.img.style.display = 'hidden';

        // hide the tooltip on leaving the area
        this.canvas.addEventListener(
            "mouseleave",
            function () {
                this.tooltip.style.display = "none";
            }.bind(this),
        );

        this.tool = tool;
        this.tool.activate();
        this.resetToolEvents();

        this.loaded = true;
    }

    createLine(order, baseline, mask, region, type, context, postponeEvents) {
        if (this.idField) {
            if (context === undefined || context === null) {
                context = {};
            }
            if (context[this.idField] === undefined) {
                // make sure the client receives a value for its id,
                // even if it's null for a new line
                context[this.idField] = null;
            }
        }

        if (!order) order = parseInt(this.getLineMaxOrder()) + 1;
        this.linesLayer.activate();
        var line = new SegmenterLine(
            order,
            baseline,
            mask,
            region,
            this.defaultTextDirection,
            type,
            context,
            this,
        );
        this.linesGroup.addChild(line.baselinePath);
        if (line.maskPath) {
            if (line.order % 2) this.evenMasksGroup.addChild(line.maskPath);
            else this.oddMasksGroup.addChild(line.maskPath);
        }

        if (!postponeEvents) {
            this.bindLineEvents(line);
            this.bindMaskEvents(line);
        }
        this.lines.push(line);
        return line;
    }

    finishLine(line) {
        if (line.baselinePath.length < this.lengthThreshold) {
            line.remove();
        } else {
            this.bindLineEvents(line);
            line.updateDataFromCanvas();
            line.type = this.lastSelectedLineType;
        }
        this.isDrawing = false;
        this.resetToolEvents(); // unregistering
    }

    createRegion(order, polygon, type, context, postponeEvents) {
        if (this.idField) {
            if (context === undefined || context === null) {
                context = {};
            }
            if (context[this.idField] === undefined) {
                // make sure the client receives a value for its id,
                // even if it's null for a new region
                context[this.idField] = null;
            }
        }
        if (!order) order = parseInt(this.getMaxRegionOrder()) + 1;
        this.regionsLayer.activate();
        var region = new SegmenterRegion(order, polygon, type, context, this);
        if (!postponeEvents) this.bindRegionEvents(region);
        this.regions.push(region);
        this.regionsGroup.addChild(region.polygonPath);
        return region;
    }

    finishRegion(region) {
        if (Math.abs(region.polygonPath.area) < this.regionAreaThreshold) {
            // dropping this silently makes a region the user believes they drew
            // disappear with no explanation
            region.remove();
            this.trigger("baseline-editor:region-too-small", {
                area: Math.abs(region.polygonPath.area),
                threshold: this.regionAreaThreshold,
            });
        } else {
            this.bindRegionEvents(region);
            region.updateDataFromCanvas();
            region.type = this.lastSelectedRegionType;
            region.refresh();
        }
        this.isDrawing = false;
        this.resetToolEvents();
    }

    bindRegionEvents(region) {
        region.polygonPath.onMouseDown = function (event) {
            if (
                this.activeTool === "pan" ||
                this.isMoveDrag(event.event) ||
                this.splitting ||
                // this.selecting ||
                isRightClick(event.event) ||
                this.mode != "regions" ||
                // locked regions don't capture clicks, so drawing/writing over them works
                region.locked
            )
                return;

            // if what we are clicking on is already selected,
            // check there isn't something below (new UI: the selection stays)
            if (region.selected && !this.newUiEnabled) {
                let hit;
                for (let i = 0; i < this.regions.length; i++) {
                    if (this.regions[i] != region) {
                        hit = this.regions[i].polygonPath.hitTest(event.point);
                        if (hit) {
                            this.selecting = this.regions[i];
                            break;
                        }
                    }
                }
                if (!hit) this.selecting = region;
            } else {
                this.selecting = region;
            }

            if (this.newUiEnabled && this.pressPoints(region, event)) return;

            // new UI: grabbing a border moves that whole edge along its normal (resize)
            const edge = this.newUiEnabled ? this.regionEdgeAt(region, event.point) : null;
            if (edge) {
                this.tool.onMouseDrag = function (event) {
                    this.selecting = region;
                    if (event.event.shiftKey) return;
                    const delta = event.delta.project(edge.normal);
                    this.movePointInView(edge.curve.segment1.point, delta);
                    this.movePointInView(edge.curve.segment2.point, delta);
                }.bind(this);
                this.tool.onMouseUp = function (event) {
                    this.onMouseUp(event);
                    this.resetToolEvents();
                    this.updateRegionsFromCanvas();
                }.bind(this);
                return;
            }

            var dragging = region.polygonPath.getNearestLocation(
                event.point,
            ).segment;
            this.tool.onMouseDrag = function (event) {
                this.selecting = region;
                if (!event.event.shiftKey) {
                    this.movePointInView(dragging.point, event.delta);
                }
            }.bind(this);

            var hit = region.polygonPath.hitTest(event.point, {
                segments: true,
                tolerance: this.handleTolerance(20),
            });
            if (hit && hit.type == "segment") {
                if (
                    this.selection.segments.findIndex(
                        (e) =>
                            e.path.id == hit.segment.path.id &&
                            e.index == hit.segment.index,
                    ) == -1
                ) {
                    this.addToSelection(hit.segment);
                } else {
                    this.removeFromSelection(hit.segment);
                }
            }
            this.tool.onMouseUp = function (event) {
                this.onMouseUp(event);
                this.resetToolEvents();
                this.updateRegionsFromCanvas();
            }.bind(this);
        }.bind(this);


        region.polygonPath.onDoubleClick = function (event) {
            // Creates a new control point in the region
            if (event.event.ctrlKey || this.mode != "regions" || region.locked) return;
            let location = this.insertLocation(region.polygonPath, event);
            if (!location) return;
            region.polygonPath.insert(
                location.index + 1,
                location,
            );
        }.bind(this);
    }

    /**
     * Where a double click on `path` adds a point: the nearest spot on it. In
     * the new UI none away from the edge, on a point (two quick clicks on
     * points make a double click) or with a modifier key held.
     */
    insertLocation(path, event) {
        const location = path.getNearestLocation(event.point);
        if (!location || !this.newUiEnabled) return location;
        const { shiftKey, altKey, ctrlKey, metaKey } = event.event;
        if (shiftKey || altKey || ctrlKey || metaKey) return null;
        const ratio = this.getRatio();
        if (!this.edgeLocation(path, event.point)) return null;
        const onPoint = path.segments.some(
            (s) => s.point.getDistance(location.point) <= HANDLE_TOLERANCE / ratio,
        );
        return onPoint ? null : location;
    }

    /** Grab radius around a point: fixed on screen in the new UI, in image pixels before. */
    handleTolerance(legacyTolerance) {
        return this.newUiEnabled ? HANDLE_TOLERANCE / this.getRatio() : legacyTolerance;
    }

    /**
     * The region border under `point`, if any (new UI): the edge (curve) and its
     * unit normal. Corners are left to point dragging, so they don't count.
     */
    regionEdgeAt(region, point) {
        const hit = region.polygonPath.hitTest(point, {
            segments: true,
            stroke: true,
            tolerance: HIT_TOLERANCE / this.getRatio(),
        });
        if (!hit || hit.type !== "stroke" || !hit.location) return null;
        const curve = hit.location.curve;
        const vector = curve.segment2.point.subtract(curve.segment1.point);
        if (vector.isZero()) return null;
        return { curve, normal: vector.rotate(90).normalize() };
    }

    /** Cursor over a region (new UI): move on a corner, resize on a border. */
    regionCursorAt(region, point) {
        const edge = this.regionEdgeAt(region, point);
        if (edge) return this.resizeCursor(edge.normal);
        const corner = region.polygonPath.hitTest(point, {
            segments: true,
            tolerance: HIT_TOLERANCE / this.getRatio(),
        });
        return corner ? MOVE_POINT_CURSOR : "pointer";
    }

    /** The resize cursor matching an edge normal (the direction the edge moves). */
    resizeCursor(normal) {
        const angle = ((normal.angle % 180) + 180) % 180;
        if (angle < 22.5 || angle >= 157.5) return "ew-resize";
        if (angle < 67.5) return "nwse-resize";
        if (angle < 112.5) return "ns-resize";
        return "nesw-resize";
    }

    bindLineEvents(line) {
        if (line.baselinePath) {
            line.baselinePath.onMouseDown = function (event) {
                if (
                    this.activeTool === "pan" ||
                    this.isMoveDrag(event.event) ||
                    this.splitting ||
                    isRightClick(event.event) ||
                    (this.newUiEnabled && this.isDrawing) ||
                    this.mode != "lines" ||
                    this.selecting
                )
                    return;
                this.selecting = line;
                if (this.newUiEnabled && this.pressPoints(line, event)) return;

                var hit = line.baselinePath.hitTest(event.point, {
                    segments: true,
                    tolerance: this.handleTolerance(20),
                });

                if (hit && hit.type == "segment") {
                    if (
                        this.selection.segments.findIndex(
                            (e) =>
                                e.path &&
                                e.path.id == hit.segment.path.id &&
                                e.index == hit.segment.index,
                        ) == -1
                    ) {
                        this.addToSelection(hit.segment);
                    } else {
                        this.removeFromSelection(hit.segment);
                    }
                }
                var dragging = line.baselinePath.getNearestLocation(
                    event.point,
                ).segment;
                this.tool.onMouseDrag = function (event) {
                    if (!event.event.shiftKey) {
                        this.movePointInView(dragging.point, event.delta);
                        this.setCursor("move");
                        line.refresh();
                    }
                }.bind(this);

                this.tool.onMouseUp = function (event) {
                    this.onMouseUp(event);
                    this.resetToolEvents();
                    line.updateDataFromCanvas();
                }.bind(this);
            }.bind(this);

            line.baselinePath.onDoubleClick = function (event) {
                if (event.event.ctrlKey || this.mode != "lines") return;
                let location = this.insertLocation(line.baselinePath, event);
                if (!location) return;
                line.baselinePath.insert(
                    location.index + 1,
                    location,
                );
                // line.baselinePath.smooth({ type: 'catmull-rom', 'factor': 0.2 });
            }.bind(this);

            line.baselinePath.onMouseMove = function (event) {
                if (this.newUiEnabled || event.event.ctrlKey || this.mode != "lines") return;
                if (line.selected) this.setCursor("grab");
                else this.setCursor("pointer");
                var hit = line.baselinePath.hitTest(event.point, {
                    segments: true,
                    tolerance: this.handleTolerance(5),
                });
                if (hit && hit.type == "segment") {
                    this.setCursor("pointer");
                }
            }.bind(this);

            line.baselinePath.onMouseLeave = function (_event) {
                if (!this.newUiEnabled) this.setCursor();
            }.bind(this);

            // line.baselinePath.onMouseDrag = function(event) {
            //     if (event.event.ctrlKey || this.mode != 'lines') return;
            //     this.setCursor('move');
            // }.bind(this);
        }
    }

    bindMaskEvents(line) {
        // same for the masks
        if (line.maskPath) {
            line.maskPath.onMouseDown = function (event) {
                if (
                    this.activeTool === "pan" ||
                    this.isMoveDrag(event.event) ||
                    this.splitting ||
                    isRightClick(event.event) ||
                    (this.newUiEnabled && this.isDrawing) ||
                    this.selecting ||
                    !["lines", "masks"].includes(this.mode)
                )
                    return;
                this.selecting = line;
                if (this.newUiEnabled && this.pressPoints(line, event)) return;

                var hit = line.maskPath.hitTest(event.point, {
                    segments: true,
                    tolerance: this.handleTolerance(20),
                });
                if (hit && hit.type == "segment") {
                    if (
                        this.selection.segments.findIndex(
                            (e) =>
                                e.path &&
                                e.path.id == hit.segment.path.id &&
                                e.index == hit.segment.index,
                        ) == -1
                    ) {
                        if (this.mode !== "masks") {
                            // in masks mode, this causes mask to get deselected and replaced
                            // with line selection, which is not desired behavior
                            this.addToSelection(hit.segment);
                        }
                    } else {
                        this.removeFromSelection(hit.segment);
                    }
                }
                var dragging = line.maskPath.getNearestLocation(
                    event.point,
                ).segment;
                this.tool.onMouseDrag = function (event) {
                    if (!event.event.shiftKey && !event.event.ctrlKey) {
                        this.movePointInView(dragging.point, event.delta);
                    }
                }.bind(this);

                this.tool.onMouseUp = function (event) {
                    this.onMouseUp(event);
                    this.resetToolEvents();
                    line.updateDataFromCanvas();
                }.bind(this);
            }.bind(this);
            line.maskPath.onDoubleClick = function (event) {
                // new UI masks mode: a new point where the edge was double clicked
                // (saved once it's moved: until then it's on a straight edge, which
                // saving reduces away)
                if (
                    !this.newUiEnabled ||
                    !["lines", "masks"].includes(this.mode) ||
                    this.isMoveDrag(event.event)
                )
                    return;
                const location = this.insertLocation(line.maskPath, event);
                if (location) line.maskPath.insert(location.index + 1, location.point);
            }.bind(this);
            line.maskPath.onMouseMove = function (event) {
                if (
                    this.newUiEnabled ||
                    event.event.ctrlKey ||
                    !["lines", "masks"].includes(this.mode)
                )
                    return;
                if (line.selected) this.setCursor("grab");
                else this.setCursor("pointer");
            }.bind(this);
            line.maskPath.onMouseLeave = function (_event) {
                if (!this.newUiEnabled) this.setCursor();
            }.bind(this);
            line.maskPath.onMouseDrag = function (event) {
                if (
                    event.event.ctrlKey ||
                    !["lines", "masks"].includes(this.mode)
                )
                    return;
                if (this.canvas.style.cursor !== "move") {
                    this.setCursor("move");
                }
            }.bind(this);
        }
    }

    /**
     * New UI: the paths whose points a line or region is edited by: a region's
     * outline; a line's baseline, and its mask once it can be edited (the line
     * is selected). The baseline comes first: it wins where both are near.
     */
    editPaths(item) {
        if (item instanceof SegmenterRegion) return [item.polygonPath].filter(Boolean);
        return [item.baselinePath, item.maskPath].filter(
            (path) => path && path.visible && !path.locked,
        );
    }

    /** New UI: the first point of `paths` within reach of `point`, if any. */
    pointAt(paths, point) {
        const tolerance = HANDLE_TOLERANCE / this.getRatio();
        for (const path of paths) {
            const hit = path.hitTest(point, { segments: true, tolerance });
            if (hit && hit.type === "segment") return hit.segment;
        }
        return null;
    }

    /** New UI: the first of `paths` with an edge within reach of `point`. */
    edgeAt(paths, point) {
        for (const path of paths) {
            const location = this.edgeLocation(path, point);
            if (location) return { path, location };
        }
        return null;
    }

    /** New UI: the line or region a path belongs to. */
    ownerOfPath(path) {
        return (
            this.lines.find((l) => l.baselinePath === path || l.maskPath === path) ||
            this.regions.find((r) => r.polygonPath === path) ||
            null
        );
    }

    isPointSelected(segment) {
        return this.selection.segments.some(
            (s) => s.path && s.path === segment.path && s.index === segment.index,
        );
    }

    /** New UI: unpicks every point, or those of `item`'s paths. */
    clearPoints(item = null) {
        const paths = item
            ? [item.baselinePath, item.maskPath, item.polygonPath].filter(Boolean)
            : null;
        for (let i = this.selection.segments.length - 1; i >= 0; i--) {
            const segment = this.selection.segments[i];
            if (!segment.path) this.selection.segments.splice(i, 1);
            else if (!paths || paths.includes(segment.path)) this.removeFromSelection(segment);
        }
    }

    /**
     * New UI press on a line or region: its points. On a selected item a click
     * on a point picks just that one and Shift-click adds or removes it (the
     * item stays selected); a drag from a picked point moves every picked point.
     * Shift-drag from an item draws a selection box, as from the empty page.
     * Returns false for the item's usual press (select it, drag the point
     * nearest).
     */
    pressPoints(item, event) {
        const paths = this.editPaths(item);
        if (!paths.length) return false;
        const ratio = this.getRatio();
        const segment = this.pointAt(paths, event.point);
        const wasSelected = item.selected;
        const notify = () =>
            this.trigger("baseline-editor:selection", { target: item, selection: this.selection });

        if (event.event.shiftKey) {
            if (segment && wasSelected) {
                if (this.isPointSelected(segment)) this.removeFromSelection(segment);
                else this.addToSelection(segment);
                // `selecting` stays set until mouseup: the tool's own press
                // (box selection with Shift) must not start
                this.tool.onMouseDrag = null;
                this.tool.onMouseUp = function () {
                    this.selecting = null;
                    this.resetToolEvents();
                    notify();
                }.bind(this);
                return true;
            }
            // a Shift-click toggles the item (on mouseup); a Shift-drag boxes
            const start = event;
            this.tool.onMouseDrag = function (dragEvent) {
                if (dragEvent.point.getDistance(start.point) * ratio < 4) return;
                this.selecting = null;
                this.tool.onMouseUp = null;
                this.startLassoSelection(start);
                this.tool.onMouseDrag(dragEvent);
            }.bind(this);
            this.tool.onMouseUp = function (upEvent) {
                this.onMouseUp(upEvent);
                this.resetToolEvents();
            }.bind(this);
            return true;
        }

        if (!segment) {
            // pressing the item elsewhere drops its picked points
            this.clearPoints();
            // a region's border resizes it (bindRegionEvents)
            if (item instanceof SegmenterRegion && this.regionEdgeAt(item, event.point)) {
                return false;
            }
            // the edge of a selected line or mask: the pen adds a point there
            const edge =
                wasSelected &&
                !(item instanceof SegmenterRegion) &&
                this.edgeAt(paths, event.point);
            if (edge) return this.pressEdge(item, edge.path, edge.location, notify);
            // elsewhere on the item a click selects it; a drag moves nothing
            this.tool.onMouseDrag = null;
            this.tool.onMouseUp = function (upEvent) {
                this.onMouseUp(upEvent);
                this.resetToolEvents();
            }.bind(this);
            return true;
        }
        if (!this.isPointSelected(segment)) {
            this.clearPoints();
            this.addToSelection(segment);
        }
        let moved = false;
        this.tool.onMouseDrag = function (dragEvent) {
            moved = true;
            this.selection.segments.forEach((s) => {
                if (s.path) this.movePointInView(s.point, dragEvent.delta);
            });
            this.pointOwners().forEach((owner) => owner.refresh());
            this.canvas.style.cursor = MOVE_POINT_CURSOR;
        }.bind(this);
        this.tool.onMouseUp = function (upEvent) {
            this.resetToolEvents();
            if (moved) this.pointOwners().forEach((owner) => owner.updateDataFromCanvas());
            if (moved && wasSelected) {
                // the points moved: their lines or regions stay selected
                this.selecting = null;
                notify();
            } else {
                // a click (or a drag on an item not yet selected) picks just
                // this point and selects just its item
                this.clearPoints();
                this.onMouseUp(upEvent);
                this.addToSelection(segment);
            }
            this.setCursor();
        }.bind(this);
        return true;
    }

    /** New UI: the spot on `path` within grab reach of `point`, if any. */
    edgeLocation(path, point) {
        const location = path.getNearestLocation(point);
        const reach = HIT_TOLERANCE / this.getRatio();
        return location && location.point.getDistance(point) <= reach ? location : null;
    }

    /**
     * New UI press with the pen, on the edge of a selected line or mask: a
     * click adds a point there, a drag adds it and moves it along.
     */
    pressEdge(item, path, location, notify) {
        let added = null;
        const add = () => {
            added = path.insert(location.index + 1, location.point);
            this.clearPoints();
            this.addToSelection(added);
        };
        this.tool.onMouseDrag = function (dragEvent) {
            if (!added) add();
            this.movePointInView(added.point, dragEvent.delta);
            item.refresh();
            this.canvas.style.cursor = MOVE_POINT_CURSOR;
        }.bind(this);
        this.tool.onMouseUp = function () {
            this.resetToolEvents();
            if (!added) add();
            this.selecting = null;
            item.updateDataFromCanvas();
            notify();
            this.setCursor();
        }.bind(this);
        return true;
    }

    /** New UI: the lines and regions the picked points belong to. */
    pointOwners() {
        const owners = new Set();
        this.selection.segments.forEach((s) => {
            const owner = s.path && this.ownerOfPath(s.path);
            if (owner) owners.add(owner);
        });
        return [...owners];
    }

    resetToolEvents() {
        this.tool.onMouseDown = this.onMouseDown.bind(this);
        this.tool.onMouseUp = null; //this.onMouseUp.bind(this);
        this.tool.onMouseDrag = this.onMouseDrag.bind(this);
        this.tool.onMouseMove = null;
    }

    attachTooltip(obj, target) {
        target.onMouseEnter = function (_event) {
            if (obj.tooltipText) {
                this.tooltip.textContent = obj.tooltipText;
                this.tooltip.style.display = "block";
            } else {
                this.tooltip.style.display = "none";
            }
        }.bind(this);
        target.onMouseLeave = function (_event) {
            this.tooltip.style.display = "none";
        }.bind(this);
    }

    /** A drag that moves the selection: Ctrl, and in the new UI Alt (Option). */
    isMoveDrag(event) {
        return event.ctrlKey || (this.newUiEnabled && event.altKey);
    }

    /**
     * New UI: the line or region under `point`, selected or not; with
     * `selectedFirst`, the selection wins over what lies on top of it (as clicks
     * do).
     */
    selectableAt(point, selectedFirst = false) {
        const options = {
            fill: true,
            stroke: true,
            tolerance: HIT_TOLERANCE / this.getRatio(),
        };
        const hit =
            (selectedFirst && this.hitSelected(point, options)) ||
            paper.project.hitTest(point, options);
        if (!hit) return null;
        if (this.mode === "regions") {
            return this.regions.find((r) => r.polygonPath === hit.item && !r.locked) || null;
        }
        return (
            this.lines.find(
                (l) => l.baselinePath === hit.item || l.maskPath === hit.item,
            ) || null
        );
    }

    /**
     * New UI cursor: what a press under the pointer would do, from the tool,
     * the modifier keys (Alt moves the selection, Shift adds to it) and what's
     * under the pointer. `mods` is the latest pointer or key event.
     */
    cursorFor(point, mods) {
        if (this.isDrawing || this.splitting) return "crosshair";
        if (this.activeTool === "pan" || this.shapesHidden) return "grab";
        if (["cut", "add-lines", "add-regions"].includes(this.activeTool)) return "crosshair";
        if (mods.altKey) {
            return this.hasSelection() || this.selectableAt(point) ? "grab" : "default";
        }
        const target = this.selectableAt(point, !mods.shiftKey);
        if (mods.shiftKey) return target ? "copy" : "crosshair";
        if (!target) return "default";
        if (!target.selected) return "pointer";
        if (target instanceof SegmenterRegion) {
            const cursor = this.regionCursorAt(target, point);
            return cursor === "pointer" ? "default" : cursor;
        }
        const paths = this.editPaths(target);
        if (this.pointAt(paths, point)) return MOVE_POINT_CURSOR;
        // near an edge (masks have no stroke for a stroke hit test)
        if (this.edgeAt(paths, point)) return ADD_POINT_CURSOR;
        return "default";
    }

    /** New UI: sets the cursor for the pointer's last position. */
    refreshCursor(mods = this.lastPointer) {
        if (!this.lastPointer || !paper.view) return;
        const point = paper.view.getEventPoint(this.lastPointer);
        this.canvas.style.cursor = this.cursorFor(point, mods);
    }

    /** New UI: Shift and Alt change the cursor without moving the pointer. */
    bindModifierKeys() {
        const { signal } = this.globalEvents;
        const onModifier = (event) => {
            if (["Shift", "Alt"].includes(event.key)) this.refreshCursor(event);
        };
        document.addEventListener("keydown", onModifier, { signal });
        document.addEventListener("keyup", onModifier, { signal });
    }

    /** New UI: the paths of the selection, as one moves them. */
    selectedPaths() {
        if (this.mode === "regions") {
            return this.selection.regions.map((r) => r.polygonPath);
        }
        return this.selection.lines
            .flatMap((l) => [l.baselinePath, l.maskPath])
            .filter(Boolean);
    }

    /**
     * New UI: a hit on the selection, for item mouse events, so a selected line
     * or region keeps the clicks over it.
     */
    hitSelected(point, options) {
        // the paths that take clicks: region outlines; a line's baseline, then
        // its mask's points and outline (not its inside: another line lying
        // over it stays clickable there)
        const targets =
            this.mode === "regions"
                ? this.selection.regions.map((r) => [r.polygonPath, options])
                : this.selection.lines.flatMap((l) => [
                    [l.baselinePath, options],
                    [
                        l.maskPath,
                        { segments: true, curves: true, tolerance: options.tolerance },
                    ],
                ]);
        for (const [path, pathOptions] of targets) {
            if (!path) continue;
            let interactive = path.isInserted();
            for (let item = path; interactive && item; item = item.parent) {
                interactive = item.visible && !item.locked;
            }
            if (!interactive) continue;
            const hit = path.hitTest(point, pathOptions);
            if (hit) return hit;
        }
        return null;
    }

    /**
     * New UI: moves the selected lines (baseline and mask together) or regions
     * by `delta`, as rigid shapes: the move stops at the image's edges (a
     * shape already past one can still move back in).
     */
    moveSelectionWhole(delta) {
        const paths = this.selectedPaths();
        if (!paths.length) return;
        const bounds = paths
            .slice(1)
            .reduce((all, path) => all.unite(path.bounds), paths[0].bounds);
        const maxX = this.img.naturalWidth / this.scale;
        const maxY = this.img.naturalHeight / this.scale;
        const clamp = (value, low, high) =>
            Math.min(Math.max(value, Math.min(0, low)), Math.max(0, high));
        const step = new Point(
            clamp(delta.x, -bounds.left, maxX - bounds.right),
            clamp(delta.y, -bounds.top, maxY - bounds.bottom),
        );
        paths.forEach((path) => path.translate(step));
        if (this.mode === "regions") {
            this.selection.regions.forEach((r) => r.refresh());
        } else {
            this.selection.lines.forEach((l) => l.refresh());
        }
    }

    multiMove(event) {
        var delta = event.delta;
        if (this.newUiEnabled && event.event.altKey) {
            this.moveSelectionWhole(delta);
            return;
        }
        if (["lines", "masks"].includes(this.mode)) {
            if (this.selection.segments.length) {
                // if segments are selected, move those
                for (let i in this.selection.segments) {
                    this.movePointInView(
                        this.selection.segments[i].point,
                        delta,
                    );
                }
                for (let i in this.selection.lines) {
                    // refresh hints positions
                    this.selection.lines[i].refresh();
                }
            } else {
                // move the entire line
                for (let i in this.selection.lines) {
                    let line = this.selection.lines[i];
                    if (line.baselinePath && this.mode === "lines") {
                        for (let j in line.baselinePath.segments) {
                            this.movePointInView(
                                line.baselinePath.segments[j].point,
                                delta,
                            );
                        }
                    }
                    if (line.maskPath) {
                        for (let j in line.maskPath.segments) {
                            this.movePointInView(
                                line.maskPath.segments[j].point,
                                delta,
                            );
                        }
                    }
                    // refresh hint positions
                    line.refresh();
                }
            }
        } else if (this.mode == "regions") {
            if (this.selection.segments.length) {
                for (let i in this.selection.segments) {
                    this.movePointInView(
                        this.selection.segments[i].point,
                        delta,
                    );
                }
            } else {
                for (let i in this.selection.regions) {
                    let region = this.selection.regions[i];
                    for (let j in region.polygonPath.segments) {
                        this.movePointInView(
                            region.polygonPath.segments[j].point,
                            delta,
                        );
                    }
                }
            }
        }
    }

    onMouseDrag(event) {
        if (this.isMoveDrag(event.event)) {
            this.multiMove(event);
            if (this.newUiEnabled) {
                this.canvas.style.cursor = event.event.altKey ? "grabbing" : MOVE_POINT_CURSOR;
            }
            this.tool.onMouseUp = function (_event) {
                this.resetToolEvents();
                if (this.newUiEnabled) this.setCursor();
                // TODO: Should moving masks also move lines??
                if (["lines", "masks"].includes(this.mode)) {
                    for (let i in this.selection.lines) {
                        this.selection.lines[i].updateDataFromCanvas();
                    }
                } else if (this.mode == "regions") {
                    for (let i in this.selection.regions) {
                        this.selection.regions[i].updateDataFromCanvas();
                    }
                }
            }.bind(this);
        }
    }

    onMouseDown(event) {
        if (isRightClick(event.event)) return;
        if (this.newUiEnabled && this.shapesHidden) {
            // nothing to edit while the shapes are hidden: a drag pans the page
            this.panCursorUntilUp();
            if (this.activeTool !== "pan") this.startPan(event.event);
            return;
        }
        if (!this.selecting) {
            if (this.newUiEnabled && event.event.altKey) {
                // Alt-drag moves the selection; with none, the item under the pointer
                if (!this.hasSelection() && this.activeTool !== "pan") {
                    const target = this.selectableAt(event.point);
                    if (target) {
                        target.select();
                        this.trigger("baseline-editor:selection", {
                            target,
                            selection: this.selection,
                        });
                    }
                }
                return;
            } else if (
                event.event.ctrlKey ||
                (this.newUiEnabled && this.activeTool === "pan")
            ) {
                // don't do any segmentation action if moving items or panning
                if (this.newUiEnabled && this.activeTool === "pan") this.panCursorUntilUp();
                return;
            } else if (this.splitting) {
                this.startCuter(event);
            } else if (event.event.shiftKey) {
                // lasso selection tool
                this.startLassoSelection(event);
            } else if (
                (this.mode == "regions" && !this.newUiEnabled) ||
                this.activeTool === "add-regions"
            ) {
                this.startNewRegion(event);
            } else if (!this.newUiEnabled || this.activeTool === "add-lines") {
                // mode = 'lines'
                // create a new line
                if (this.newUiEnabled) this.startNewPolyline(event);
                else this.startNewLine(event);
            } else if (this.newUiEnabled) {
                // normal mouse tool, click outside selection = deselect all,
                // and dragging from there pans the stage
                this.purgeSelection();
                this.panCursorUntilUp();
                this.startPan(event.event);
            }
        }
    }

    /** New UI: the closed hand while the page is dragged, until the button is up. */
    panCursorUntilUp() {
        this.canvas.style.cursor = "grabbing";
        document.addEventListener("mouseup", () => this.setCursor(), {
            once: true,
            signal: this.globalEvents.signal,
        });
    }

    onMouseUp(event) {
        if (this.selecting) {
            // selection
            if (event.event.shiftKey) {
                this.selecting.toggleSelect();
                if (!this.newUiEnabled) this.startLassoSelection(event);
            } else {
                this.selecting.select();
                this.purgeSelection(this.selecting);
            }
            this.trigger("baseline-editor:selection", {
                target: this.selecting,
                selection: this.selection,
            });
            this.selecting = null;
        } else if (this.hasSelection()) {
            this.purgeSelection();
        }
    }

    getRegionsAt(pt) {
        // returns all the regions that contains the given point pt
        return this.regions.filter((r) => r.polygonPath.contains(pt));
    }

    startNewLine(event) {
        this.purgeSelection();
        this.isDrawing = true;

        let clickLocation = [event.point.x, event.point.y];
        // check if we start from a known region, if we do we bind the line to it.
        let region = this.getRegionsAt(clickLocation).pop() || null;
        let newLine = this.createLine(
            null,
            [clickLocation],
            null,
            region,
            null,
            null,
            true,
        );
        let point = newLine.extend(event.point).point; // the point that we move around
        newLine.select(); // select it to make drawing more precise

        // adds all the events bindings
        let onCancel = function (event) {
            if (event.keyCode == 27) {
                // escape
                newLine.remove();
                this.resetToolEvents();
                this.isDrawing = false;
                document.removeEventListener("keyup", onCancel);
                return false;
            }
            return null;
        }.bind(this);

        this.tool.onMouseDown = function (event) {
            if (isRightClick(event.event)) {
                point = newLine.extend(event.point).point;
            } else {
                this.finishLine(newLine);
                document.removeEventListener("keyup", onCancel);
            }
        }.bind(this);

        this.tool.onMouseMove = function (event) {
            this.tool.onMouseDrag = null; // manually disable free drawing now to avoid having both
            // follow the mouse cursor with the last created point
            this.movePointInView(point, event.delta);
            newLine.showDirection();
        }.bind(this);
        this.tool.onMouseDrag = function (event) {
            // adding points to current line
            this.tool.onMouseMove = null; // we don't want the first point to move around
            point = newLine.extend(event.point).point;
            this.tool.onMouseUp = function (_event) {
                newLine.baselinePath.simplify(10);
                this.finishLine(newLine);
                document.removeEventListener("keyup", onCancel);
            }.bind(this);
        }.bind(this);
        document.addEventListener("keyup", onCancel, { once: true });
    }

    /*
     * New UI "add lines" tool: every click adds a point, a rubber band follows
     * the cursor to the next one. Esc, or a click on the last point (a double
     * click), finishes the line; Esc before a second point drops it.
     * Dragging out from the first point still draws a freehand line.
     */
    startNewPolyline(event) {
        this.purgeSelection();
        this.isDrawing = true;

        const clickLocation = [event.point.x, event.point.y];
        // a line started in a region belongs to it
        const region = this.getRegionsAt(clickLocation).pop() || null;
        const newLine = this.createLine(null, [clickLocation], null, region, null, null, true);
        let lastPoint = event.point.clone(); // last fixed point
        let point = newLine.extend(event.point.clone()).point; // follows the cursor
        let pressing = true; // the first click is still held
        let freehand = false;
        newLine.select(); // select it to make drawing more precise

        // screen pixels in project units: the canvas is also scaled by the wheel zoom
        const pixels = (px) => {
            const canvas = paper.view.element;
            const cssScale = canvas.getBoundingClientRect().width / canvas.clientWidth || 1;
            return px / (paper.view.zoom * cssScale);
        };
        const follow = (to) => {
            point.x = to.x;
            point.y = to.y;
            this.movePointInView(point, { x: 0, y: 0 });
            newLine.showDirection();
        };
        const onKeyDown = (ev) => {
            if (ev.key !== "Escape") return;
            // the line is finished, not a selection to clear
            ev.preventDefault();
            ev.stopImmediatePropagation();
            finish();
        };
        const finish = () => {
            document.removeEventListener("keydown", onKeyDown, true);
            // drop the point following the cursor; under two points, the line is dropped
            if (!freehand) newLine.baselinePath.lastSegment.remove();
            newLine.showDirection();
            this.finishLine(newLine);
        };

        this.tool.onMouseDown = (ev) => {
            // panning (space held) or moving items doesn't add points
            if (this.activeTool === "pan" || ev.event.ctrlKey) return;
            if (ev.point.getDistance(lastPoint) <= pixels(6)) {
                finish();
                return;
            }
            follow(ev.point);
            lastPoint = point.clone();
            point = newLine.extend(ev.point.clone()).point;
        };
        this.tool.onMouseMove = (ev) => {
            if (this.activeTool !== "pan") follow(ev.point);
        };
        this.tool.onMouseUp = () => {
            pressing = false;
        };
        this.tool.onMouseDrag = (ev) => {
            if (this.activeTool === "pan" || !(pressing || freehand)) return;
            if (!freehand) {
                // a click that moves a little is still a click
                if (ev.point.getDistance(lastPoint) < pixels(6)) return;
                freehand = true;
                this.tool.onMouseMove = null;
                this.tool.onMouseUp = () => {
                    newLine.baselinePath.simplify(10);
                    finish();
                };
            }
            point = newLine.extend(ev.point.clone()).point;
        };
        document.addEventListener("keydown", onKeyDown, {
            capture: true,
            signal: this.globalEvents.signal,
        });
    }

    startNewRegion(event) {
        this.purgeSelection();
        this.isDrawing = true;
        let newRegion = this.createRegion(
            null,
            [
                [event.point.x, event.point.y],
                [event.point.x, event.point.y + 1],
                [event.point.x + 1, event.point.y + 1],
                [event.point.x + 1, event.point.y],
            ],
            null,
            null,
            true,
        );
        newRegion.select();

        let onCancel = function (event) {
            if (event.keyCode == 27) {
                // escape
                newRegion.remove();
                this.resetToolEvents();
                document.removeEventListener("keyup", onCancel);
                this.isDrawing = false;
                return false;
            }
            return null;
        }.bind(this);
        let onRegionDraw = function (event) {
            let pt = { x: event.point.x, y: event.point.y };
            this.movePointInView(pt, { x: 0, y: 0 }); // make sure it stays inside boundaries
            newRegion.polygonPath.segments[1].point.y = pt.y;
            newRegion.polygonPath.segments[2].point.x = pt.x;
            newRegion.polygonPath.segments[2].point.y = pt.y;
            newRegion.polygonPath.segments[3].point.x = pt.x;
        }.bind(this);

        this.tool.onMouseDown = function (_event) {
            this.finishRegion(newRegion);
            document.removeEventListener("keyup", onCancel);
        }.bind(this);
        this.tool.onMouseMove = onRegionDraw;
        this.tool.onMouseDrag = function (event) {
            this.tool.onMouseUp = function (_event) {
                this.finishRegion(newRegion);
                document.removeEventListener("keyup", onCancel);
            }.bind(this);
            onRegionDraw(event);
        }.bind(this);
        document.addEventListener("keyup", onCancel, { once: true });
    }

    startCuter(event) {
        // rectangle cutter
        let clip = this.makeSelectionRectangle(event);
        let onCancel = function (event) {
            if (event.keyCode == 27) {
                // escape
                clip.remove();
                this.resetToolEvents();
                document.removeEventListener("mouseup", finishCut);
                document.removeEventListener("keyup", onCancel);
                return false;
            }
            return null;
        }.bind(this);
        let finishCut = function (_event) {
            if (["lines", "masks"].includes(this.mode)) {
                this.splitLinesByPath(clip);
            } else if (this.mode == "regions") {
                this.splitRegionsByPath(clip);
            }
            clip.remove();

            this.resetToolEvents();
            document.removeEventListener("mouseUp", finishCut);
            document.removeEventListener("keyup", onCancel);
        }.bind(this);

        this.tool.onMouseDrag = function (event) {
            this.updateSelectionRectangle(clip, event);
            this.splitHelper(clip, event);
        }.bind(this);
        document.addEventListener("mouseup", finishCut, { once: true });
        document.addEventListener("keyup", onCancel, { once: true });
    }

    startLassoSelection(event) {
        let clip = this.makeSelectionRectangle(event);
        let onCancel = function (event) {
            if (event.keyCode == 27) {
                // escape
                clip.remove();
                this.purgeSelection();
                this.resetToolEvents();
                document.removeEventListener("mouseup", finishSelection);
                document.removeEventListener("keyup", onCancel);
                return false;
            }
            return null;
        }.bind(this);
        let finishSelection = function (_event) {
            clip.remove();
            this.resetToolEvents();
            document.removeEventListener("mouseup", finishSelection);
            document.removeEventListener("keyup", onCancel);
            this.trigger("baseline-editor:selection", {
                target: this.selecting,
                selection: this.selection,
            });
        }.bind(this);

        if (this.newUiEnabled) {
            // new UI: the box adds every line or region it touches to the selection
            const before = new Set(
                this.mode === "regions" ? this.selection.regions : this.selection.lines,
            );
            const picked = new Set();
            this.tool.onMouseDrag = function (event) {
                this.updateSelectionRectangle(clip, event);
                this.lassoSelectWhole(clip, before, picked);
            }.bind(this);
            const { signal } = this.globalEvents;
            document.addEventListener("mouseup", finishSelection, { signal });
            document.addEventListener("keyup", onCancel, { signal });
            return;
        }

        let allLines =
            (this.selection.lines.length && this.selection.lines) || this.lines;
        let allRegions =
            (this.selection.regions.length && this.selection.regions) ||
            this.regions;
        let tmpSelected = [];
        this.tool.onMouseDrag = function (event) {
            this.updateSelectionRectangle(clip, event);
            if (["lines", "masks"].includes(this.mode)) {
                this.lassoSelectionLines(clip, allLines, tmpSelected);
            } else if (this.mode == "regions") {
                this.lassoSelectionRegions(clip, allRegions, tmpSelected);
            }
        }.bind(this);

        document.addEventListener("mouseup", finishSelection);
        document.addEventListener("keyup", onCancel);
    }

    movePointInView(point, delta) {
        point.x += delta.x;
        point.y += delta.y;
        if (point.x < 0) point.x = 0;
        if (point.x > this.img.naturalWidth / this.scale)
            point.x = this.img.naturalWidth / this.scale;
        if (point.y < 0) point.y = 0;
        if (point.y > this.img.naturalHeight / this.scale)
            point.y = this.img.naturalHeight / this.scale;
    }

    empty() {
        for (let i = this.lines.length - 1; i >= 0; i--) {
            this.lines[i].remove();
        }
        this.lines = [];
        for (let i = this.regions.length - 1; i >= 0; i--) {
            this.regions[i].remove();
        }
        this.regions = [];
    }

    getRatio() {
        let bounds = this.img.getBoundingClientRect();
        let imgRatio = bounds.width / this.img.naturalWidth;
        return imgRatio * this.scale;
    }

    refresh() {
        /*
           Call when either the available space or the source image size changed.
         */
        if (this.destroyed) return;
        if (this.img.naturalWidth === 0) {
            console.warn("segmenter.refresh called with an empty image");
            return;
        }

        if (this.newUiEnabled && paper.view) {
            this.fitViewToPanel();
            this.applyRegionMode();
            return;
        }

        var bounds = this.img.getBoundingClientRect();
        var boundsWidth = parseInt(bounds.width);
        var boundsHeight = parseInt(bounds.height);
        // the panel is hidden, it is refreshed when it is shown again
        if (!boundsWidth || !boundsHeight) return;

        if (paper.view) {
            var imgRatio = boundsWidth / this.img.naturalWidth;
            var ratio = (imgRatio / paper.view.zoom) * this.scale;
            if (
                paper.view.viewSize[0] != boundsWidth &&
                paper.view.viewSize[1] != boundsHeight
            ) {
                paper.view.viewSize = [boundsWidth, boundsHeight];
                paper.view.scale(ratio, [0, 0]);
            }

            this.applyRegionMode();
        }
    }

    /**
     * New UI: the canvas covers the visible panel only (its clipping parent,
     * where it sits at the top left) and the view matrix maps the image onto
     * it, wherever the zoom has put the image. A canvas the size of the zoomed
     * image grows to tens of megapixels at high zoom and is reallocated on every
     * zoom step, which stalls the page (and can crash it on hidpi screens).
     */
    fitViewToPanel() {
        const panel = this.canvas.parentElement.getBoundingClientRect();
        const image = this.img.getBoundingClientRect();
        const width = Math.round(panel.width);
        const height = Math.round(panel.height);
        // the panel is hidden, it is refreshed when it is shown again
        if (!width || !height) return;
        if (paper.view.viewSize.width !== width || paper.view.viewSize.height !== height) {
            paper.view.viewSize = new Size(width, height);
        }
        // project units are image pixels / this.scale
        const zoom = (image.width / this.img.naturalWidth) * this.scale;
        paper.view.matrix = new paper.Matrix(
            zoom, 0, 0, zoom, image.left - panel.left, image.top - panel.top,
        );
    }

    loadLine(line, region) {
        let context = {};
        if (
            (line.baseline !== null && line.baseline.length) ||
            (line.mask !== null && line.mask.length)
        ) {
            if (this.idField) context[this.idField] = line[this.idField];
            if (!line.baseline) this.toggleMasks(true);
            return this.createLine(
                null,
                line.baseline,
                line.mask,
                region,
                line.type,
                context,
            );
        } else {
            console.log("EDITOR SKIPPING invalid line: ", line);
            return null;
        }
    }

    loadRegion(region) {
        let context = {};
        if (this.idField) context[this.idField] = region[this.idField];
        let r = this.createRegion(null, region.box, region.type, context);
        r.locked = !!region.locked;
        for (let j in region.lines) {
            this.loadLine(region.lines[j], r);
        }
        return r;
    }

    load(data) {
        /* Loads a list of lines containing each a baseline polygon and a mask polygon
         * [{baseline: [[x1, y1], [x2, y2], ..], mask:[[x1, y1], [x2, y2], ]}, {..}] */
        for (let i in data.regions) {
            this.loadRegion(data.regions[i]);
        }

        // now load orphan lines
        for (let i in data.lines) {
            this.loadLine(data.lines[i], null);
        }
    }

    exportJSON() {
        /* Returns a list of lines containing each a baseline polygon and a mask polygon
         * {
           regions: [[[xr1, yr1], [xr2, yr2], [xr3, yr3]], [..]],
           lines:[{baseline: [[x1, y1], [x2, y2], ..], mask:[[x1, y1], [x2, y2], ]}, {..}]
           }
         */
        return {
            regions: this.regions.map((region) => region.polygon),
            lines: this.lines.map(
                function (line) {
                    return {
                        baseline: line.baseline,
                        mask: line.mask,
                    };
                }.bind(this),
            ),
        };
    }

    /**
     * Re-evaluate the saved/unsaved styling of every region, after a save
     * attempt resolved (or failed) and pks may have changed.
     */
    refreshRegionSavedState() {
        for (let i in this.regions) {
            this.regions[i].refreshSavedState();
        }
    }

    trigger(eventName, data) {
        var event = new CustomEvent(eventName, { detail: data });
        this.events.dispatchEvent(event);
    }

    updateLinesFromCanvas() {
        for (let i in this.lines) {
            this.lines[i].updateDataFromCanvas();
        }
    }

    updateRegionsFromCanvas() {
        for (let i in this.regions) {
            this.regions[i].updateDataFromCanvas();
        }
    }

    toggleLineMode() {
        // wide: default mode
        // mask: show the boundary of the line
        // slim: set the strokeWidth at 1px
        if (this.showMasks) {
            // mask -> slim
            this.toggleMasks(false);
            this.toggleLineStrokes(false);

            this.toggleLineModeBtn.classList.add("btn-secondary");
            this.toggleLineModeBtn.classList.remove("btn-success");
        } else {
            if (!this.wideLineStrokes) {
                // slim -> wide
                this.toggleMasks(false);
                this.toggleLineStrokes(true);

                this.toggleLineModeBtn.classList.add("btn-info");
                this.toggleLineModeBtn.classList.remove("btn-secondary");
            } else {
                // wide -> mask
                this.toggleMasks(true);
                this.toggleLineStrokes(true);

                this.toggleLineModeBtn.classList.add("btn-success");
                this.toggleLineModeBtn.classList.remove("btn-info");
            }
        }
    }

    toggleLineStrokes(force) {
        // wide / slim
        if (force != undefined) this.wideLineStrokes = force;
        else this.wideLineStrokes = !this.wideLineStrokes;

        this.showDirectionHint = this.wideLineStrokes;

        for (let i in this.lines) {
            this.lines[i].refresh();
        }
    }

    /**
     * Whether a line's mask can be selected and edited: always in the legacy
     * UI. In the new UI masks are an overlay in lines mode, edited with their
     * line once it is selected (a line with no baseline: by its mask alone).
     */
    masksEditable(line) {
        if (!this.newUiEnabled) return true;
        if (this.mode !== "lines") return false;
        return !line || line.selected || !(line.baseline && line.baseline.length);
    }

    toggleMasks(force) {
        if (force !== undefined) this.showMasks = force;
        else this.showMasks = !this.showMasks;
        if (this.toggleMasksBtn) {
            if (this.showMasks) {
                this.toggleMasksBtn.classList.add("btn-success");
                this.toggleMasksBtn.classList.remove("btn-info");
            } else {
                this.toggleMasksBtn.classList.add("btn-info");
                this.toggleMasksBtn.classList.remove("btn-success");
            }
        }
        for (let i in this.lines) {
            let poly = this.lines[i].maskPath;
            if (poly) {
                poly.visible = this.showMasks;
                // paperjs shows handles for invisible items :(
                if (!poly.visible && poly.selected) poly.selected = false;
                if (
                    poly.visible &&
                    this.lines[i].selected &&
                    this.masksEditable(this.lines[i])
                )
                    poly.selected = true;
                // locked items get no mouse events in paper.js
                poly.locked = !this.masksEditable(this.lines[i]);
            }
        }
    }

    toggleOrdering() {
        this.showLineNumbers = !this.showLineNumbers;
        this.orderingLayer.visible = this.showLineNumbers;
        if (this.showLineNumbers) {
            this.toggleOrderingBtn.classList.add("btn-success");
            this.toggleOrderingBtn.classList.remove("btn-info");
            this.orderingLayer.bringToFront();
        } else {
            this.toggleOrderingBtn.classList.add("btn-info");
            this.toggleOrderingBtn.classList.remove("btn-success");
        }
    }
    toggleRegionLabels(force) {
        if (force !== undefined) {
            this.showRegionLabels = force;
        } else {
            this.showRegionLabels = !this.showRegionLabels;
        }
        // refresh all existing regions so they show/hide
        this.regions.forEach((r) => r.refresh());
    }

    applyRegionMode() {
        if (this.mode == "regions") {
            for (let index in this.regions) {
                let region = this.regions[index];
                region.polygonPath.strokeColor = this.shadeColor(
                    region.color,
                    -50,
                );
                region.polygonPath.fillColor = region.color;
            }
            this.regionsGroup.bringToFront();
            this.regionsLayer.opacity = 1;
            this.linesLayer.opacity = this.inactiveLayerOpacity;
        } else {
            // this.regionsGroup.strokeColor = this.regionColor;
            for (let index in this.regions) {
                let region = this.regions[index];
                region.polygonPath.strokeColor = region.color;
            }
            this.regionsGroup.fillColor = null;
            this.regionsGroup.sendToBack();
            this.regionsLayer.opacity = this.inactiveLayerOpacity;
            this.linesLayer.opacity = 1;
        }
    }

    toggleRegionMode() {
        this.purgeSelection();
        if (this.mode == "lines") {
            this.mode = "regions";
        } else {
            this.mode = "lines";
        }
        this.applyRegionMode();
        if (this.toggleRegionModeBtn) {
            this.toggleRegionModeBtn.classList.toggle("btn-info");
            this.toggleRegionModeBtn.classList.toggle("btn-success");
        }
    }

    showContextMenu() {
        if (!this.hasSelection()) {
            this.contextMenu.style.display = "none";
            return;
        }

        if (this.linkRegionBtn) this.linkRegionBtn.style.display = "none";
        if (this.unlinkRegionBtn) this.unlinkRegionBtn.style.display = "none";
        if (this.mergeBtn) this.mergeBtn.style.display = "none";
        if (this.reverseBtn) this.reverseBtn.style.display = "none";
        if (this.deletePointBtn) this.deletePointBtn.style.display = "none";

        if (this.selection.lines.length) {
            if (this.reverseBtn) this.reverseBtn.style.display = "block";

            // we can only merge if all lines contain a baseline
            if (
                this.selection.lines.filter((l) => l.baseline !== null).length >
                1
            ) {
                this.mergeBtn.style.display = "block";
            }
            if (this.regions.length > 0) {
                if (
                    this.selection.lines.filter((l) => l.region == null)
                        .length > 0
                ) {
                    // at least one line without region
                    this.linkRegionBtn.style.display = "block";
                }
                if (
                    this.selection.lines.filter((l) => l.region !== null)
                        .length > 0
                ) {
                    // at least one line with a region
                    this.unlinkRegionBtn.style.display = "block";
                }
            }

            if (this.lineTypes.length) this.setTypeBtn.style.display = "block";
            else this.setTypeBtn.style.display = "none";
        }

        if (this.selection.regions.length) {
            if (this.regionTypes.length)
                this.setTypeBtn.style.display = "block";
            else this.setTypeBtn.style.display = "none";
        }

        if (this.selection.segments.length) {
            if (this.deletePointBtn)
                this.deletePointBtn.style.display = "block";
        }

        this.contextMenu.style.display = "block";
    }

    showTypeSelect() {
        if (this.selection.lines.length) {
            this.lineTypesSelect.style.display = "block";
            this.lineTypesSelect.style.top = this.setTypeBtn.offsetTop + "px";
            this.lineTypesSelect.style.left =
                this.setTypeBtn.offsetLeft +
                this.setTypeBtn.clientWidth +
                10 +
                "px";
            this.lineTypesSelect.focus();
            // if all type are the same selects it in the type selector
            if (
                this.selection.lines.every(
                    (line, i, arr) => line.type === arr[0].type,
                )
            ) {
                this.lineTypesSelect.value =
                    this.selection.lines[0].type || "None";
            } else {
                this.lineTypesSelect.value = "None";
            }
        } else if (this.selection.regions.length) {
            this.regionTypesSelect.style.display = "block";
            this.regionTypesSelect.style.top = this.setTypeBtn.offsetTop + "px";
            this.regionTypesSelect.style.left =
                this.setTypeBtn.offsetLeft +
                this.setTypeBtn.clientWidth +
                10 +
                "px";
            this.regionTypesSelect.focus();
            // if all type are the same selects it in the type selector
            if (
                this.selection.regions.every(
                    (reg, i, arr) => reg.type === arr[0].type,
                )
            ) {
                this.regionTypesSelect.value =
                    this.selection.regions[0].type || "None";
            } else {
                this.regionTypesSelect.value = "None";
            }
        } else {
            // avoid unbinding keyboard then
            return;
        }

        var self = this; // mandatory for unbinding

        function unbindKb() {
            document.removeEventListener("keydown", bindKb);
            self.disableShortcuts = false;
            self.regionTypesSelect.blur();
            self.lineTypesSelect.blur();
        }

        function bindKb(ev) {
            if (ev.keyCode == 27) {
                // escape
                unbindKb.bind(this)();
                ev.stopPropagation();
            } else if (ev.keyCode == 13) {
                // enter
                self.setSelectionType(document.activeElement.value);
                unbindKb.bind(this)();
                ev.stopPropagation();
            } else {
                let num = Number(ev.key);
                if (
                    !isNaN(num) &&
                    num <= document.activeElement.childElementCount
                ) {
                    self.setSelectionType(
                        document.activeElement.children[num].value,
                    );
                    unbindKb.bind(this)();
                    ev.stopPropagation();
                }
            }
        }

        // disable other shortcuts
        this.disableShortcuts = true;
        document.addEventListener("keydown", bindKb);
    }

    createTypeSelects() {
        this.regionTypesSelect = document.createElement("select");
        this.regionTypesSelect.style.position = "absolute";
        this.regionTypesSelect.autocomplete = "off";
        this.regionTypesSelect.style.display = "none";
        this.regionTypes.forEach(
            function (type, i) {
                let opt = document.createElement("option");
                opt.value = type;
                opt.text = type + " (" + i + ")";
                this.regionTypesSelect.appendChild(opt);
            }.bind(this),
        );
        this.regionTypesSelect.size = this.regionTypes.length + 1;
        this.contextMenu.appendChild(this.regionTypesSelect);
        this.regionTypesSelect.addEventListener(
            "blur",
            function (_ev) {
                this.regionTypesSelect.style.display = "none";
                this.disableShortcuts = false;
            }.bind(this),
        );
        this.regionTypesSelect.addEventListener(
            "dblclick",
            function () {
                this.setSelectionType(this.regionTypesSelect.value);
                this.disableShortcuts = false;
                this.regionTypesSelect.blur();
            }.bind(this),
        );

        this.lineTypesSelect = document.createElement("select");
        this.lineTypesSelect.style.position = "absolute";
        this.lineTypesSelect.autocomplete = "off";
        this.lineTypesSelect.style.display = "none";
        this.lineTypes.forEach(
            function (type, i) {
                let opt = document.createElement("option");
                opt.value = type;
                opt.text = type + " (" + i + ")";
                this.lineTypesSelect.appendChild(opt);
            }.bind(this),
        );
        this.lineTypesSelect.size = this.lineTypes.length + 1;
        this.contextMenu.appendChild(this.lineTypesSelect);
        this.lineTypesSelect.addEventListener(
            "blur",
            function (_ev) {
                this.lineTypesSelect.style.display = "none";
                this.disableShortcuts = false;
            }.bind(this),
        );
        this.lineTypesSelect.addEventListener(
            "dblclick",
            function () {
                this.setSelectionType(this.lineTypesSelect.value);
                this.disableShortcuts = false;
                this.lineTypesSelect.blur();
            }.bind(this),
        );
    }

    renameTypes(regionNames, lineNames) {
        renameTypes(this.regions, regionNames);
        renameTypes(this.lines, lineNames);
        this.regions.forEach((region) => region.refresh());
        this.lines.forEach((line) => line.refresh());

        // new regions and lines get these types
        if (regionNames.has(this.lastSelectedRegionType))
            this.lastSelectedRegionType = null;
        if (lineNames.has(this.lastSelectedLineType))
            this.lastSelectedLineType = null;
    }

    setSelectionType(value) {
        if (value == "None") value = null;
        if (this.selection.lines.length > 0) this.lastSelectedLineType = value;

        for (let i = 0; i < this.selection.lines.length; i++) {
            let line = this.selection.lines[i];
            if (line.type != value) {
                line.type = value;
                this.addToUpdateQueue({ lines: line });
                line.refresh();
            }
        }

        if (this.selection.regions.length > 0) this.lastSelectedRegionType = value;

        for (let i = 0; i < this.selection.regions.length; i++) {
            let region = this.selection.regions[i];
            if (region.type != value) {
                region.type = value;
                this.addToUpdateQueue({ regions: this.selection.regions[i] });
                region.refresh();
            }
        }
    }

    hasSelection() {
        return (
            this.selection.lines.length > 0 ||
            this.selection.segments.length > 0 ||
            this.selection.regions.length > 0
        );
    }

    addToSelection(obj) {
        if (obj instanceof SegmenterLine) {
            if (this.selection.lines.findIndex((e) => e.id == obj.id) == -1)
                this.selection.lines.push(obj);
        } else if (obj instanceof SegmenterRegion) {
            if (this.selection.regions.findIndex((e) => e.id == obj.id) == -1)
                this.selection.regions.push(obj);
        } else {
            // must be a segment
            if (
                this.selection.segments.findIndex(
                    (e) =>
                        e.path &&
                        e.path.id == obj.path.id &&
                        e.index == obj.index,
                ) == -1
            ) {
                this.selection.segments.push(obj);
                obj.selected = true;
            }
        }
        if (!this.newUiEnabled) {
            this.showContextMenu();
        }
    }

    removeFromSelection(obj) {
        if (
            this.newUiEnabled &&
            (obj instanceof SegmenterLine || obj instanceof SegmenterRegion)
        ) {
            this.clearPoints(obj);
        }
        if (obj instanceof SegmenterLine) {
            this.selection.lines.splice(
                this.selection.lines.findIndex((e) => e.id == obj.id),
                1,
            );
        } else if (obj instanceof SegmenterRegion) {
            this.selection.regions.splice(
                this.selection.regions.findIndex((e) => e.id == obj.id),
                1,
            );
        } else {
            // must be a segment
            let fi = this.selection.segments.findIndex(
                (e) =>
                    e.path &&
                    obj.path &&
                    e.path.id == obj.path.id &&
                    e.index == obj.index,
            );
            if (fi !== -1) {
                this.selection.segments.splice(fi, 1);
                obj.point.selected = false;
            }
        }
        if (!this.newUiEnabled) {
            this.showContextMenu();
        }
    }

    purgeSelection(except) {
        for (let i = this.selection.lines.length - 1; i >= 0; i--) {
            if (!except || except != this.selection.lines[i]) {
                this.selection.lines[i].unselect();
            }
        }
        for (let i = this.selection.regions.length - 1; i >= 0; i--) {
            if (!except || except != this.selection.regions[i]) {
                this.selection.regions[i].unselect();
            }
        }
        for (let i = this.selection.segments.length - 1; i >= 0; i--) {
            if (this.selection.segments[i].path == null) {
                // clean up any remaining references (paperjs bug?)
                this.selection.segments.splice(i);
            } else if (
                !except ||
                (this.newUiEnabled
                    ? ![except.baselinePath, except.maskPath, except.polygonPath].includes(
                        this.selection.segments[i].path,
                    )
                    : except.baselinePath != this.selection.segments[i].path)
            ) {
                if (this.mode === "masks") {
                    // also unselect paths if in new UI "mask" mode; this usually happens in
                    // SegmenterLine.unselect
                    this.selection.segments[i].path.selected = false;
                }
                this.removeFromSelection(this.selection.segments[i]);
            }
        }
        if (!this.newUiEnabled) {
            this.showContextMenu();
        }
    }

    makeSelectionRectangle(event) {
        let shape = new Rectangle([event.point.x, event.point.y], [1, 1]);
        var clip = new Path.Rectangle(shape, 0);
        clip.opacity = 1;
        clip.strokeWidth = Math.max(2, 2 / this.getRatio());
        clip.strokeColor = "grey";
        clip.dashArray = [10, 4];
        clip.originalPoint = event.point;
        return clip;
    }

    updateSelectionRectangle(clip, event) {
        clip.bounds.width = Math.max(
            1,
            Math.abs(clip.originalPoint.x - event.point.x),
        );
        if (event.point.x > clip.originalPoint.x) {
            clip.bounds.x = clip.originalPoint.x;
        } else {
            clip.bounds.x = event.point.x;
        }
        clip.bounds.height = Math.max(
            1,
            Math.abs(clip.originalPoint.y - event.point.y),
        );
        if (event.point.y > clip.originalPoint.y) {
            clip.bounds.y = clip.originalPoint.y;
        } else {
            clip.bounds.y = event.point.y;
        }
    }

    clipSelectPoly(clip, segments, tmpSelected) {
        for (let j in segments) {
            let segment = segments[j];
            if (segment.point.isInside(clip.bounds)) {
                this.addToSelection(segment);
                tmpSelected.push(segment);
            } else {
                let fi = tmpSelected.findIndex(
                    (s) =>
                        s.path &&
                        s.path.id == segment.path.id &&
                        s.index == segment.index,
                );
                if (fi !== -1) {
                    tmpSelected.slice(fi);
                    this.removeFromSelection(segment);
                }
            }
        }
    }

    /**
     * New UI lasso: selects the lines (by baseline or mask) or regions the box
     * touches; those it no longer touches go back to how they were (`before`).
     * On the items selected before (`before`) it also picks the points inside
     * the box; `picked` keeps those, to unpick the ones the box leaves.
     */
    lassoSelectWhole(clip, before, picked) {
        const box = clip.bounds;
        const touches = (path) =>
            path &&
            path.visible &&
            box.intersects(path.bounds) &&
            (path.isInside(box) || path.intersects(clip) || path.contains(box.center));
        const items =
            this.mode === "regions"
                ? this.regions.filter((r) => !r.locked)
                : this.lines;
        items.forEach((item) => {
            const hit =
                this.mode === "regions"
                    ? touches(item.polygonPath)
                    : touches(item.baselinePath) || touches(item.maskPath);
            if (hit) item.select();
            else if (!before.has(item)) item.unselect();
        });
        before.forEach((item) => {
            if (!item.selected) return;
            this.editPaths(item).flatMap((path) => path.segments).forEach((segment) => {
                if (segment.point.isInside(box)) {
                    if (!this.isPointSelected(segment)) {
                        this.addToSelection(segment);
                        picked.add(segment);
                    }
                } else if (picked.has(segment)) {
                    this.removeFromSelection(segment);
                    picked.delete(segment);
                }
            });
        });
    }

    lassoSelectionRegions(clip, allRegions, tmpSelected) {
        // draws a rectangle lasso selection tool that selects every segment it crosses
        for (let i in allRegions) {
            let region = allRegions[i];
            this.clipSelectPoly(clip, region.polygonPath.segments, tmpSelected);
            if (
                region.polygonPath.intersects(clip) ||
                region.polygonPath.isInside(clip.bounds)
            )
                region.select();
            else if (allRegions.length == this.regions.length)
                region.unselect();
        }
    }

    lassoSelectionLines(clip, allLines, tmpSelected) {
        // draws a rectangle lasso selection tool that selects every segment it crosses
        for (let i in allLines) {
            let allSegments;
            let line = allLines[i];
            if (this.showMasks && line.maskPath) {
                if (
                    line.baselinePath &&
                    (!this.newUiEnabled || this.mode === "lines")
                ) {
                    allSegments = line.baselinePath.segments.concat(
                        line.maskPath.segments,
                    );
                } else {
                    allSegments = line.maskPath.segments;
                }
            } else {
                allSegments = line.baselinePath.segments;
            }
            this.clipSelectPoly(clip, allSegments, tmpSelected);
            if (
                this.mode === "lines" &&
                ((line.baselinePath && line.baselinePath.intersects(clip)) ||
                    (line.baselinePath &&
                        line.baselinePath.isInside(clip.bounds)) ||
                    (this.showMasks &&
                        line.maskPath &&
                        line.maskPath.intersects(clip)))
            ) {
                line.select();
            } else if (
                this.mode === "lines" &&
                allLines.length == this.lines.length
            ) {
                line.unselect();
            }
        }
    }

    splitHelper(clip, _event) {
        if (["lines", "masks"].includes(this.mode)) {
            this.lines.forEach(
                function (line) {
                    if (!line.baselinePath) return;
                    let intersections =
                        line.baselinePath.getIntersections(clip);
                    for (var i = 0; i < intersections.length; i++) {
                        new Path.Circle({
                            center: intersections[i].point,
                            radius: 5,
                            fillColor: "red",
                        })
                            .removeOnDrag()
                            .removeOnUp();

                        if (intersections.length) {
                            // show what is going to be cut
                            let cut = new Path({
                                strokeColor: "red",
                                strokeWidth: 2,
                            })
                                .removeOnDrag()
                                .removeOnUp();
                            intersections.forEach((location) =>
                                cut.add(location),
                            );
                            cut.bringToFront();
                            line.baselinePath.segments.forEach(
                                function (segment) {
                                    if (clip.contains(segment.point)) {
                                        cut.insert(segment.index, segment);
                                    }
                                }.bind(this),
                            );
                        }
                    }
                }.bind(this),
            );
        } else if (this.mode == "regions") {
            this.regions.forEach(
                function (region) {
                    // locked regions are not considered by the cut tool
                    if (region.locked) return;
                    let inter = region.polygonPath.intersect(clip);
                    inter.strokeColor = "red";
                    inter.strokeWidth = 2;
                    inter.fillColor = "red";
                    inter.removeOnDrag().removeOnUp();
                }.bind(this),
            );
        }
    }

    getLineMaxOrder() {
        if (!this.lines.length) return -1;
        return this.lines.map((l) => l.order).reduce((a, b) => Math.max(a, b));
    }

    getMaxRegionOrder() {
        if (!this.regions.length) return -1;
        return this.regions
            .map((r) => r.order)
            .reduce((a, b) => Math.max(a, b));
    }

    getDeterminant(v1, v2) {
        let matrix = [
            [v1.x, v2.x],
            [v1.y, v2.y],
        ];
        return math.det(matrix);
    }

    splitRegionsByPath(path) {
        this.regions.forEach((region) => {
            // locked regions are not considered by the cut tool
            if (region.locked) return;
            if (region.polygonPath.getIntersections(path).length < 2) return;

            // remove everything in the selection rectangle;
            // the result only has children if there are several pieces left
            const result = region.polygonPath.subtract(path, { insert: false });
            const [first, ...others] = (result.children || [result])
                .filter((piece) => piece.segments.length)
                .map((piece) => piece.segments.slice());
            if (!first) return;

            region.polygonPath.removeSegments();
            region.polygonPath.addSegments(first);
            others.forEach((segments) =>
                this.createRegion(
                    null,
                    segments,
                    region.type,
                    null,
                    false,
                ).updateDataFromCanvas(),
            );
            region.refresh();
            region.updateDataFromCanvas();
        });
    }

    splitLinesByPath(path, lines = this.lines) {
        lines.forEach(
            function (line) {
                if (line.baseline !== null) {
                    let intersections =
                        line.baselinePath.getIntersections(path);
                    for (var i = 0; i < intersections.length; i += 2) {
                        if (i + 1 >= intersections.length) {
                            // one intersection remaining
                            // remove everything in the selection rectangle
                            let location = intersections[i];
                            if (line.maskPath) {
                                line.maskPath.reorient(true);
                                let normal = line.baselinePath.getNormalAt(
                                    intersections[i].offset,
                                );
                                normal.length = line.maskPath.bounds.height;
                                let anchor = intersections[i].point;
                                let p = new Path.Line(
                                    anchor.subtract(normal),
                                    anchor.add(normal),
                                );
                                let inters = line.maskPath.getIntersections(p);
                                if (inters.length > 1) {
                                    line.maskPath.splitAt(inters[1]);
                                    let trash = line.maskPath.splitAt(
                                        inters[0],
                                    );
                                    trash.remove();
                                    line.maskPath.closePath();
                                }
                            }
                            let newSegment = line.baselinePath.insert(
                                location.index + 1,
                                location,
                            );
                            if (
                                path.contains(
                                    line.baselinePath.firstSegment.point,
                                )
                            ) {
                                line.baselinePath.removeSegments(
                                    0,
                                    newSegment.index,
                                );
                            } else if (
                                path.contains(
                                    line.baselinePath.lastSegment.point,
                                )
                            ) {
                                line.baselinePath.removeSegments(
                                    newSegment.index + 1,
                                );
                            }
                        } else {
                            let newMask = null;
                            // calculate the normals before splitting
                            let normal1 = line.baselinePath.getNormalAt(
                                intersections[i].offset,
                            );
                            let normal2 = line.baselinePath.getNormalAt(
                                intersections[i + 1].offset,
                            );
                            let split = line.baselinePath.splitAt(
                                intersections[i + 1],
                            );
                            let trash = line.baselinePath.splitAt(
                                intersections[i],
                            );
                            trash.remove();

                            // projects the intersections into the mask to cut it as well.
                            if (line.maskPath !== null) {
                                normal1.length = normal2.length =
                                    line.maskPath.bounds.height;
                                let anchor1 = intersections[i].point;
                                let anchor2 = intersections[i + 1].point;
                                let clip = new Path({
                                    segments: [
                                        anchor1.add(normal1),
                                        anchor1.subtract(normal1),
                                        anchor2.subtract(normal2),
                                        anchor2.add(normal2),
                                    ],
                                });
                                let ng = line.maskPath.divide(clip, {
                                    insert: false,
                                });
                                clip.remove();
                                // we are left with 3 polygons,
                                // calculating the determinant of the normals
                                // against their center point
                                // to determine on which side they are.
                                if (ng.children) {
                                    let a = intersections[i].point,
                                        b = intersections[i + 1].point;
                                    // if we have more than 3 we don't know what to do with them
                                    for (let n in ng.children.slice(0, 3)) {
                                        let ip = ng.children[n].bounds.center;
                                        // test it against both lines
                                        let det1 = this.getDeterminant(
                                            normal1,
                                            { x: ip.x - a.x, y: ip.y - a.y },
                                        );
                                        let det2 = this.getDeterminant(
                                            normal2,
                                            { x: ip.x - b.x, y: ip.y - b.y },
                                        );
                                        // pattern should be -- / ++ / -+
                                        if (
                                            Math.sign(det1) == Math.sign(det2)
                                        ) {
                                            if (det1 < 0) {
                                                line.maskPath.removeSegments();
                                                ng.children[n].segments.forEach(
                                                    (s) => line.maskPath.add(s),
                                                );
                                                line.maskPath.closePath();
                                            } else {
                                                newMask =
                                                    ng.children[n].segments;
                                            }
                                        }
                                    }
                                }
                            }

                            let newLine = this.createLine(
                                null,
                                split,
                                newMask || null,
                                line.region,
                                line.type,
                                null,
                            );
                            newLine.updateDataFromCanvas();
                        }

                        line.refresh();
                        line.updateDataFromCanvas();
                    }
                }
            }.bind(this),
        );
    }

    reverseSelection() {
        for (let i = 0; i < this.selection.lines.length; i++) {
            this.selection.lines[i].reverse();
        }
    }

    linkSelection() {
        for (let i in this.selection.lines) {
            let line = this.selection.lines[i];
            // look for an intersection with a region
            let prev = line.region;

            for (let j in this.regions) {
                let region = this.regions[j];
                let center = line.baselinePath.getPointAt(
                    line.baselinePath.length / 2,
                );
                if (region.polygonPath.contains(center)) {
                    line.region = region;
                    continue;
                }
            }
            if (line.region != prev) {
                this.addToUpdateQueue({ lines: [line] });
            }
        }
        if (!this.newUiEnabled) {
            this.showContextMenu();
        }
    }

    unlinkSelection() {
        for (let i in this.selection.lines) {
            let line = this.selection.lines[i];
            let prev = line.region;
            line.region = null;
            if (line.region != prev) {
                this.addToUpdateQueue({ lines: [line] });
            }
        }
        if (!this.newUiEnabled) {
            this.showContextMenu();
        }
    }

    mergeSelection() {
        if (
            this.selection.lines.filter((sel) => sel.baselinePath === null)
                .length > 0
        ) {
            return;
        }

        this.trigger("baseline-editor:merge", {
            lines: this.selection.lines.map((l) => l.get()),
        });
    }

    frontendMergeSelection() {
        /* This is a frontend only merge selection. It is kept here in
           case we want to revive it at some point,
           for instance when we want the frontend to talk to an older backend. */

        /* strategy is:
           1) order the lines by their position,
           line direction doesn't matter since .join() can merge from start or end points
           2) join the lines 2 by 2 setting tolerance to the shortest distance between
           the starting and ending points of both lines.
           3) Delete the left over
         */
        if (
            this.selection.lines.filter((sel) => sel.baselinePath === null)
                .length > 0
        ) {
            return;
        }

        this.selection.lines.sort(function (first, second) {
            // let vector = first.baselinePath.segments[1].point.subtract(
            //     first.baselinePath.firstSegment.point);
            // let rightToLeft = Math.cos(vector.angle/180*Math.PI) < 0;  // right to left
            // // if (vertical) return first.baselinePath.position.y -
            // second.baselinePath.position.y; // td
            // if (rightToLeft) return second.baselinePath.position.x -
            // first.baselinePath.position.x;
            // else
            return (
                first.baselinePath.position.x - second.baselinePath.position.x
            );
        });

        this.trigger("baseline-editor:delete", {
            lines: this.selection.lines.slice(1),
        });

        while (this.selection.lines.length > 1) {
            let l1 = this.selection.lines[0],
                l2 = this.selection.lines[1];
            if (l1.baselinePath !== null && l2.baselinePath != null) {
                l1.baselinePath.addSegments(l2.baselinePath.segments);
            }
            if (l1.maskPath != null && l2.maskPath != null) {
                let closeSeg = l1.maskPath.getNearestLocation(
                    l2.maskPath.interiorPoint,
                );
                l1.maskPath.insertSegments(
                    closeSeg.index + 1,
                    l2.maskPath.segments.slice(0, -1),
                );
            }

            this.selection.lines[1].delete();
        }
        if (this.selection.lines.length) {
            this.selection.lines[0].refresh();
            this.selection.lines[0].updateDataFromCanvas();
        }
    }

    addToUpdateQueue(items) {
        // {lines:[], regions:[]}
        this.updateQueue.lines = this.updateQueue.lines.concat(
            items.lines || [],
        );
        this.updateQueue.regions = this.updateQueue.regions.concat(
            items.regions || [],
        );
    }

    consumeUpdateQueue() {
        // make copies to void race conditions
        let lines = this.updateQueue.lines.map((l) => l.get());
        let regions = this.updateQueue.regions.map((r) => r.get());

        // empty the queue asap
        this.updateQueue = { lines: [], regions: [] };

        if (lines.length || regions.length) {
            this.trigger("baseline-editor:update", {
                lines: lines,
                regions: regions,
            });
        }
    }

    getAverageLineHeight() {
        // somewhat computational intensive so we 'cache' it.
        if (!this.averageLineHeight) this.computeAverageLineHeight();
        return this.averageLineHeight;
    }

    computeAverageLineHeight() {
        if (this.lines.length == 0) {
            this.averageLineHeight = 0;
        } else if (this.lines.length == 1) {
            this.averageLineHeight = 20 / this.scale;
        } else {
            this.averageLineHeight = Math.abs(
                this.lines
                    .map((l) => (l.baseline && l.baseline[0][0]) || 0)
                    .reduce((a, b) => b - a) /
                    this.lines.length /
                    2,
            );
        }
    }

    resetLineHeights() {
        this.computeAverageLineHeight();
        this.lines.forEach(
            function (line) {
                line.refresh();
            }.bind(this),
        );
    }

    setCursor(style) {
        if (style && !(this.newUiEnabled && this.activeTool === "pan")) {
            this.canvas.style.cursor = style;
        } else if (this.newUiEnabled && this.lastPointer) {
            this.refreshCursor();
        } else if (this.newUiEnabled) {
            if (this.activeTool === "pan") {
                this.canvas.style.cursor = "grab";
            } else if (this.activeTool === "cut") {
                this.canvas.style.cursor = "crosshair";
            } else if (["add-lines", "add-regions"].includes(this.activeTool)) {
                this.canvas.style.cursor = this.newUiEnabled ? "crosshair" : "copy";
            } else {
                this.canvas.style.cursor = "default";
            }
        } else {
            this.canvas.style.cursor = this.splitting ? "crosshair" : "copy";
        }
    }

    shadeColor(color, percent) {
        if (!color) return "#808080";
        let R = parseInt(color.substring(1, 3), 16);
        let G = parseInt(color.substring(3, 5), 16);
        let B = parseInt(color.substring(5, 7), 16);
        R = Math.min(255, parseInt((R * (100 + percent)) / 100));
        G = Math.min(255, parseInt((G * (100 + percent)) / 100));
        B = Math.min(255, parseInt((B * (100 + percent)) / 100));
        let RR =
            R.toString(16).length == 1 ? "0" + R.toString(16) : R.toString(16);
        let GG =
            G.toString(16).length == 1 ? "0" + G.toString(16) : G.toString(16);
        let BB =
            B.toString(16).length == 1 ? "0" + B.toString(16) : B.toString(16);
        return "#" + RR + GG + BB;
    }

    changeHue(rgb, degree) {
        // expects a string and returns an object
        function rgbToHSL(rgb) {
            // strip the leading # if it's there
            rgb = rgb.replace(/^\s*#|\s*$/g, "");

            // convert 3 char codes --> 6, e.g. `E0F` --> `EE00FF`
            if (rgb.length == 3) {
                rgb = rgb.replace(/(.)/g, "$1$1");
            }

            var r = parseInt(rgb.substr(0, 2), 16) / 255,
                g = parseInt(rgb.substr(2, 2), 16) / 255,
                b = parseInt(rgb.substr(4, 2), 16) / 255,
                cMax = Math.max(r, g, b),
                cMin = Math.min(r, g, b),
                delta = cMax - cMin,
                l = (cMax + cMin) / 2,
                h = 0,
                s = 0;

            if (delta == 0) {
                h = 0;
            } else if (cMax == r) {
                h = 60 * (((g - b) / delta) % 6);
            } else if (cMax == g) {
                h = 60 * ((b - r) / delta + 2);
            } else {
                h = 60 * ((r - g) / delta + 4);
            }

            if (delta == 0) {
                s = 0;
            } else {
                s = delta / (1 - Math.abs(2 * l - 1));
            }

            return {
                h: h,
                s: s,
                l: l,
            };
        }

        // expects an object and returns a string
        function hslToRGB(hsl) {
            var h = hsl.h,
                s = hsl.s,
                l = hsl.l,
                c = (1 - Math.abs(2 * l - 1)) * s,
                x = c * (1 - Math.abs(((h / 60) % 2) - 1)),
                m = l - c / 2,
                r,
                g,
                b;

            if (h < 60) {
                r = c;
                g = x;
                b = 0;
            } else if (h < 120) {
                r = x;
                g = c;
                b = 0;
            } else if (h < 180) {
                r = 0;
                g = c;
                b = x;
            } else if (h < 240) {
                r = 0;
                g = x;
                b = c;
            } else if (h < 300) {
                r = x;
                g = 0;
                b = c;
            } else {
                r = c;
                g = 0;
                b = x;
            }

            r = normalize_rgb_value(r, m);
            g = normalize_rgb_value(g, m);
            b = normalize_rgb_value(b, m);

            return rgbToHex(r, g, b);
        }

        function normalize_rgb_value(color, m) {
            color = Math.floor((color + m) * 255);
            if (color < 0) {
                color = 0;
            }
            return color;
        }

        function rgbToHex(r, g, b) {
            return (
                "#" +
                ((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1)
            );
        }

        var hsl = rgbToHSL(rgb);
        hsl.h += degree;
        if (hsl.h > 360) {
            hsl.h -= 360;
        } else if (hsl.h < 0) {
            hsl.h += 360;
        }
        return hslToRGB(hsl);
    }

    setColors() {
        var choices = ["#0000FF", "#9A56FF", "#11FF76"];
        if (this.baselinesColor == null) this.baselinesColor = choices[0];
        // new UI: fixed colours (see BASELINE_COLOR), whatever was chosen in
        // the legacy settings
        if (this.newUiEnabled) this.baselinesColor = BASELINE_COLOR;
        this.evenMasksColor = this.newUiEnabled ? MASK_COLOR : this.baselinesColor;
        this.oddMasksColor = this.newUiEnabled
            ? MASK_COLOR
            : this.changeHue(this.baselinesColor, 30);

        for (let index in this.lineTypes) {
            let type = this.lineTypes[index];
            if (this.directionHintColors[type] == null) {
                this.directionHintColors[type] = this.changeHue(
                    choices[1],
                    3 * (index + 1),
                );
            }
        }
        for (let index in this.regionTypes) {
            let type = this.regionTypes[index];
            if (this.regionColors[type] == null) {
                this.regionColors[type] = this.changeHue(
                    choices[2],
                    3 * (index + 1),
                );
            }
        }

        // set the inputs
        if (this.baselinesColorInput)
            this.baselinesColorInput.value = this.baselinesColor;
        for (let index in this.dirHintColorInputs) {
            let input = this.dirHintColorInputs[index];
            if (input)
                input.value = this.directionHintColors[this.lineTypes[index]];
        }
        for (let index in this.regionColorInputs) {
            let input = this.regionColorInputs[index];
            if (input) input.value = this.regionColors[this.regionTypes[index]];
        }
    }

    /**
     * "New UI"-related methods
     */

    /**
     * On mode change, purge selection and set the new mode
     * @param {String} mode - The name of the mode ("lines", "regions", or "masks")
     */
    setMode(mode) {
        // new UI: masks are edited in lines mode, with their lines
        if (this.newUiEnabled && mode === "masks") mode = "lines";
        if (this.shapesHidden) this.setShapesHidden(false);
        if (this.activeTool !== "pan") {
            // set tool back to select (default), unless in pan tool
            this.setActiveTool("select");
        }
        this.purgeSelection();
        this.mode = mode;
        switch (mode) {
            case "lines":
                // the masks stay visible behind the baselines, read-only
                this.toggleMasks(true);
                this.toggleLineStrokes(true);
                this.evenMasksGroup.bringToFront();
                this.oddMasksGroup.bringToFront();
                this.linesGroup.bringToFront();
                break;
            case "regions":
                this.toggleMasks(false);
                this.toggleLineStrokes(false);
                break;
            case "masks":
                this.toggleMasks(true);
                this.toggleLineStrokes(true);
                this.evenMasksGroup.bringToFront();
                this.oddMasksGroup.bringToFront();
                this.linesGroup.sendToBack();
                break;
        }
        this.applyRegionMode();
    }

    /**
     * Set line ordering (known on/off value, rather than toggle)
     * @param {Boolean} enabled - Whether or not the line number layer should be visible
     */
    setOrdering(enabled) {
        if (enabled === true) {
            this.showLineNumbers = true;
            this.orderingLayer.visible = !this.shapesHidden;
            this.orderingLayer.bringToFront();
        } else {
            this.showLineNumbers = false;
            this.orderingLayer.visible = false;
            this.orderingLayer.sendToBack();
        }
    }

    /**
     * New UI: hides the lines, masks, regions and line numbers, to see the
     * image alone (or shows them again). Nothing can be edited meanwhile: the
     * selection is dropped and a drag pans the page.
     * @param {Boolean} hidden
     */
    setShapesHidden(hidden) {
        if (hidden === this.shapesHidden || !paper.project) return;
        if (hidden && this.hasSelection()) {
            this.purgeSelection();
            this.trigger("baseline-editor:selection", { target: null, selection: this.selection });
        }
        this.shapesHidden = hidden;
        // the type tooltip of the last line hovered would stay up
        if (hidden && this.tooltip) this.tooltip.style.display = "none";
        paper.project.layers.forEach((layer) => {
            layer.visible = !hidden && (layer !== this.orderingLayer || this.showLineNumbers);
        });
        this.setCursor();
    }

    /**
     * New UI right click: what the context menu acts on. A line or region
     * under the pointer that isn't selected becomes the selection; one that is
     * (or empty page) keeps the selection, so a menu can act on several.
     * Returns the point clicked (project units), or null for no menu.
     * @param {MouseEvent} event - the contextmenu event, on the canvas
     */
    contextMenuAt(event) {
        if (
            !this.newUiEnabled ||
            !paper.view ||
            this.disableShortcuts ||
            this.isDrawing ||
            this.splitting ||
            this.shapesHidden
        )
            return null;
        const point = paper.view.getEventPoint(event);
        const target = this.selectableAt(point, true);
        if (target && !target.selected) {
            this.purgeSelection();
            target.select();
            this.trigger("baseline-editor:selection", { target, selection: this.selection });
        }
        return this.hasSelection() ? point : null;
    }

    /**
     * New UI: the spot on `line`'s baseline nearest `point` where it can be
     * split in two (not at its very ends), or null.
     */
    splitLocation(line, point) {
        if (!line || !line.baselinePath || line.baselinePath.segments.length < 2) return null;
        const path = line.baselinePath;
        const location = path.getNearestLocation(point);
        const margin = 6 / this.getRatio();
        if (!location || location.offset < margin || location.offset > path.length - margin) {
            return null;
        }
        return location;
    }

    /**
     * New UI: splits `line` in two at the spot of its baseline nearest `point`,
     * baseline and mask, as the cut tool would with a cut that thin there.
     */
    splitLineAt(line, point) {
        const location = this.splitLocation(line, point);
        if (!location) return;
        const ratio = this.getRatio();
        const along = location.tangent.normalize(1 / ratio);
        const across = location.normal.normalize(12 / ratio);
        const at = location.point;
        const cut = new Path({
            closed: true,
            insert: false,
            segments: [
                at.subtract(along).subtract(across),
                at.add(along).subtract(across),
                at.add(along).add(across),
                at.subtract(along).add(across),
            ],
        });
        this.purgeSelection();
        this.splitLinesByPath(cut, [line]);
        this.trigger("baseline-editor:selection", { target: null, selection: this.selection });
    }

    /**
     * Set the segmenter's disableShortcuts state
     * @param {Boolean} disabled - The current disabled state
     */
    setDisabled(disabled) {
        this.disableShortcuts = disabled;
    }

    /**
     * Set the segmenter's detachableToolbar to the detached toolbar element
     * @param {HTMLElement} element
     */
    setDetachableToolbar(element) {
        this.detachableToolbar = element;
    }
}

window.Segmenter = Segmenter;
