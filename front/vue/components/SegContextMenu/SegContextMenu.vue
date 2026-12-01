<template>
    <!-- right click on the segmentation canvas: what the toolbar offers for the selection -->
    <div
        ref="menu"
        class="escr-seg-context-menu"
        role="menu"
        :style="{ left: `${left}px`, top: `${top}px` }"
        @contextmenu.prevent
    >
        <ul
            v-if="view === 'types'"
            class="escr-vertical-menu"
        >
            <li>
                <button
                    type="button"
                    role="menuitem"
                    @click="view = 'main'"
                >
                    <BackIcon />
                    <span>Back</span>
                    <kbd>←</kbd>
                </button>
            </li>
            <li
                class="new-section escr-seg-context-heading"
                role="presentation"
            >
                {{ isLines ? "Line type" : "Region type" }}
            </li>
            <li
                v-for="(type, index) in typeOptions"
                :key="type.name"
            >
                <button
                    type="button"
                    role="menuitemradio"
                    :aria-checked="String(selectedType === type.name)"
                    @click="run(() => onChangeType(type.name))"
                >
                    <CheckIcon :class="{ 'escr-check-off': selectedType !== type.name }" />
                    <span>{{ type.name }}</span>
                    <kbd v-if="index <= 9">{{ index }}</kbd>
                </button>
            </li>
        </ul>
        <ul
            v-else
            class="escr-vertical-menu"
        >
            <template v-if="isLines">
                <li>
                    <button
                        type="button"
                        role="menuitem"
                        :disabled="lineCount < 2"
                        @click="run(onJoin)"
                    >
                        <JoinIcon />
                        <span>Join lines</span>
                        <kbd>J</kbd>
                    </button>
                </li>
                <li v-if="canSplit">
                    <button
                        type="button"
                        role="menuitem"
                        @click="run(onSplit)"
                    >
                        <SplitIcon />
                        <span>Split line here</span>
                    </button>
                </li>
                <li>
                    <button
                        type="button"
                        role="menuitem"
                        @click="run(onReverse)"
                    >
                        <ReverseIcon />
                        <span>Reverse direction</span>
                        <kbd>I</kbd>
                    </button>
                </li>
                <li v-if="!selectionIsLinked">
                    <button
                        type="button"
                        role="menuitem"
                        @click="run(onLink)"
                    >
                        <LinkIcon />
                        <span>Link to region</span>
                        <kbd>Y</kbd>
                    </button>
                </li>
                <li v-if="!selectionIsUnlinked">
                    <button
                        type="button"
                        role="menuitem"
                        @click="run(onUnlink)"
                    >
                        <UnlinkIcon />
                        <span>Unlink from region</span>
                        <kbd>U</kbd>
                    </button>
                </li>
            </template>
            <li v-if="lineCount + regionCount > 0">
                <button
                    type="button"
                    role="menuitem"
                    aria-haspopup="true"
                    @click="view = 'types'"
                >
                    <TypeIcon />
                    <span>Set type</span>
                    <NextIcon class="escr-seg-context-next" />
                </button>
            </li>
            <li class="new-section">
                <button
                    v-if="hasPointsSelection"
                    type="button"
                    role="menuitem"
                    class="escr-seg-context-danger"
                    @click="run(() => onDelete(true))"
                >
                    <DeletePointsIcon />
                    <span>Delete {{ pointCount === 1 ? "point" : `${pointCount} points` }}</span>
                    <kbd>Ctrl Del</kbd>
                </button>
                <button
                    v-if="lineCount + regionCount > 0"
                    type="button"
                    role="menuitem"
                    class="escr-seg-context-danger"
                    @click="run(() => onDelete(false))"
                >
                    <TrashIcon />
                    <span>Delete {{ deleteLabel }}</span>
                    <kbd>Del</kbd>
                </button>
            </li>
        </ul>
    </div>
</template>
<script>
import {
    ArrowLeftRight,
    Check,
    ChevronLeft,
    ChevronRight,
    CircleMinus,
    Link,
    Merge,
    Scissors,
    Tag,
    Trash,
    Unlink,
} from "lucide";
import { mapState } from "vuex";
import lucideIcon from "../Icons/Lucide/lucideIcon";
import "../VerticalMenu/VerticalMenu.css";
import "./SegContextMenu.css";

export default {
    name: "EscrSegContextMenu",
    components: {
        BackIcon: lucideIcon(ChevronLeft),
        CheckIcon: lucideIcon(Check),
        DeletePointsIcon: lucideIcon(CircleMinus),
        JoinIcon: lucideIcon(Merge),
        LinkIcon: lucideIcon(Link),
        NextIcon: lucideIcon(ChevronRight),
        ReverseIcon: lucideIcon(ArrowLeftRight),
        SplitIcon: lucideIcon(Scissors),
        TrashIcon: lucideIcon(Trash),
        TypeIcon: lucideIcon(Tag),
        UnlinkIcon: lucideIcon(Unlink),
    },
    props: {
        /** Where the page was right clicked (viewport pixels) */
        x: { type: Number, required: true },
        y: { type: Number, required: true },
        /** The segmenter's mode: "lines" or "regions" */
        mode: { type: String, required: true },
        /** The segmenter's selection: { lines, regions, segments } */
        selection: { type: Object, required: true },
        /** True if a single line is selected and can be split where clicked */
        canSplit: { type: Boolean, default: false },
        selectionIsLinked: { type: Boolean, default: false },
        selectionIsUnlinked: { type: Boolean, default: false },
        hasPointsSelection: { type: Boolean, default: false },
        /** The type shared by the whole selection, if any */
        selectedType: { type: String, default: null },
        onChangeType: { type: Function, required: true },
        onDelete: { type: Function, required: true },
        onJoin: { type: Function, required: true },
        onLink: { type: Function, required: true },
        onReverse: { type: Function, required: true },
        onSplit: { type: Function, required: true },
        onUnlink: { type: Function, required: true },
    },
    data() {
        return {
            view: "main",
            // placed where clicked, then kept inside the window once measured
            left: this.x,
            top: this.y,
        };
    },
    computed: {
        ...mapState({
            lineTypes: (state) => state.document.types.lines,
            regionTypes: (state) => state.document.types.regions,
        }),
        isLines() {
            return this.mode !== "regions";
        },
        lineCount() {
            return this.isLines ? this.selection.lines.length : 0;
        },
        regionCount() {
            return this.isLines ? 0 : this.selection.regions.length;
        },
        pointCount() {
            return this.selection.segments.filter((s) => s.path).length;
        },
        deleteLabel() {
            if (this.isLines) {
                return this.lineCount === 1 ? "line" : `${this.lineCount} lines`;
            }
            return this.regionCount === 1 ? "region" : `${this.regionCount} regions`;
        },
        typeOptions() {
            return [{ name: "None" }].concat(this.isLines ? this.lineTypes : this.regionTypes);
        },
    },
    watch: {
        view() {
            this.$nextTick(this.place);
        },
    },
    mounted() {
        // on the page itself: a panel's transform would offset a fixed position
        document.body.appendChild(this.$el);
        this.place();
        // anything else closes it: a press elsewhere, Escape, a scroll or zoom,
        // the window losing focus or changing size
        document.addEventListener("pointerdown", this.onPointerDown, true);
        document.addEventListener("keydown", this.onKeyDown, true);
        document.addEventListener("wheel", this.close, { capture: true, passive: true });
        window.addEventListener("resize", this.close);
        window.addEventListener("blur", this.close);
    },
    beforeDestroy() {
        document.removeEventListener("pointerdown", this.onPointerDown, true);
        document.removeEventListener("keydown", this.onKeyDown, true);
        document.removeEventListener("wheel", this.close, { capture: true });
        window.removeEventListener("resize", this.close);
        window.removeEventListener("blur", this.close);
    },
    methods: {
        /** Keeps the menu inside the window: it opens up or left near an edge. */
        place() {
            const menu = this.$refs.menu;
            if (!menu) return;
            const { width, height } = menu.getBoundingClientRect();
            const gap = 8;
            this.left = this.x + width + gap > window.innerWidth
                ? Math.max(gap, this.x - width)
                : this.x;
            this.top = this.y + height + gap > window.innerHeight
                ? Math.max(gap, this.y - height)
                : this.y;
        },
        run(action) {
            // the action first: closing drops the point that was clicked
            try {
                action();
            } finally {
                this.close();
            }
        },
        close() {
            this.$emit("close");
        },
        onPointerDown(event) {
            if (!this.$el.contains(event.target)) this.close();
        },
        onKeyDown(event) {
            if (event.key === "Escape") {
                event.stopPropagation();
                this.close();
            } else if (
                this.view === "types" &&
                ["ArrowLeft", "Backspace"].includes(event.key)
            ) {
                // back to the menu (not a shortcut of the editor's)
                event.stopPropagation();
                event.preventDefault();
                this.view = "main";
            }
        },
    },
};
</script>
