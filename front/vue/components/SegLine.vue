<template />

<script>
import { isEqual } from "lodash";

// the segmenter rounds the points it draws: within a pixel is the same line
function samePoints(a, b) {
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
        if (Math.abs(a[i][0] - b[i][0]) > 1 || Math.abs(a[i][1] - b[i][1]) > 1) return false;
    }
    return true;
}

export default Vue.extend({
    props: {
        line: { type: Object, required: true },
    },
    data() { return {
        segmenterObject: null,
    };},
    watch: {
        "line.loaded": {
            immediate: true,
            handler: function (n) {
                if (n) this.load();
            }
        },
        "line.baseline": function(n) {
            // changed outside of the segmenter (line transcription modal).
            // The segmenter's own edits come back here too, a line at a time
            // or many at once: it has those already, so they cost a compare.
            const drawn = this.segmenterObject;
            if (!drawn || !drawn.baselinePath || !n || !n.length) return;
            if (samePoints(n, drawn.baseline)) return;
            drawn.update(n);
        },
        "line.mask": function(n, o) {
            if (!isEqual(n, o)) {
                this.segmenterObject.update(undefined, n);
            }
        },
        "line.region": function(n, o) {
            if (n != o) {
                let region = this.line.region
                    && this.segmenter.regions.find((l) => l.context.pk == this.line.region)
                    || null;
                // Note this function's api is kinda weird
                this.segmenterObject.update(undefined, undefined, region);
            }
        },
        "line.order": function(n, o) {
            if (n != o) {
                // Note this function's api is kinda weird
                this.segmenterObject.update(undefined, undefined, undefined, n);
            }
        },
    },
    methods: {
        load() {
            this.segmenter = this.$parent.segmenter;
            let segmenterObject = this.segmenter.lines.find((l)=>l.context.pk==this.line.pk)
            if (segmenterObject === undefined) {
                let region = this.line.region
                    && this.segmenter.regions.find((l) => l.context.pk == this.line.region)
                    || null;
                this.segmenterObject = this.segmenter.loadLine(this.line, region);
            } else {
                // drawn in the editor
                this.segmenterObject = segmenterObject;
            }
        }
    }
});
</script>

<style scoped>
</style>
