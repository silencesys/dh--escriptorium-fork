<template>
    <div :class="{ 'escr-editor-tabcontent': !legacyModeEnabled }">
        <EditorGlobalToolbar
            v-if="!legacyModeEnabled"
            :on-zoom-in="zoomIn"
            :on-zoom-out="zoomOut"
            :on-zoom-reset="resetZoom"
            :on-rotate="onRotate"
            :disabled="isWorking || !partsLoaded || !!taskRunning"
            :toggle-tool="toggleTool"
            :tool="activeTool"
        >
            <template #start>
                <slot name="toolbar-start" />
            </template>
        </EditorGlobalToolbar>
        <div
            v-if="legacyModeEnabled"
            class="row"
        >
            <div
                class="col-sides"
            >
                <a
                    v-if="readDirection == 'rtl' && nextPart"
                    id="next-part"
                    href="#"
                    class="nav-btn nav-next"
                    title="Next (Page Down or Ctrl+Left Arrow)"
                    @click="getNext"
                >
                    <i class="fas fa-angle-left" /></a>
                <a
                    v-else-if="readDirection != 'rtl' && prevPart"
                    id="prev-part"
                    href="#"
                    class="nav-btn nav-prev"
                    title="Previous (Page Up or Ctrl+Right Arrow)"
                    @click="getPrevious"
                >
                    <i class="fas fa-angle-left" /></a>
                <div>
                    <button
                        id="zoom-reset"
                        class="btn btn-sm btn-info"
                        title="Reset zoom. (Ctrl+Backspace)"
                        @click="resetZoom"
                    >
                        <i class="fas fa-search" />
                    </button>

                    <button
                        id="zoom-in"
                        class="btn btn-sm btn-info mt-2"
                        title="Zoom in. (mousewheel up)"
                        @click="zoomIn"
                    >
                        <i class="fa fa-search-plus" />
                    </button>
                    <button
                        id="zoom-out"
                        class="btn btn-sm btn-info mt-1"
                        title="Zoom out. (mousewheel down)"
                        @click="zoomOut"
                    >
                        <i class="fa fa-search-minus" />
                    </button>
                </div>
            </div>

            <keep-alive>
                <PartMetadataPanel
                    v-if="visiblePanels.metadata && partsLoaded"
                    id="metadata-panel"
                    ref="metadataPanel"
                />
            </keep-alive>

            <keep-alive>
                <SourcePanel
                    v-if="visiblePanels.source && partsLoaded"
                    ref="sourcePanel"
                    :fullsizeimage="fullsizeimage"
                    :legacy-mode-enabled="legacyModeEnabled"
                    :disabled="isWorking"
                />
            </keep-alive>


            <keep-alive>
                <SegPanel
                    v-if="visiblePanels.segmentation && partsLoaded"
                    id="segmentation-panel"
                    ref="segPanel"
                    :fullsizeimage="fullsizeimage"
                    :legacy-mode-enabled="legacyModeEnabled"
                    :disabled="isWorking"
                />
            </keep-alive>

            <keep-alive>
                <VisuPanel
                    v-if="visiblePanels.visualisation && partsLoaded"
                    ref="visuPanel"
                    :legacy-mode-enabled="legacyModeEnabled"
                    :disabled="isWorking"
                />
            </keep-alive>

            <keep-alive>
                <DiploPanel
                    v-if="visiblePanels.diplomatic && partsLoaded"
                    ref="diploPanel"
                    :legacy-mode-enabled="legacyModeEnabled"
                    :disabled="isWorking"
                />
            </keep-alive>

            <div
                class="col-sides"
            >
                <a
                    v-if="readDirection == 'rtl' && prevPart"
                    id="prev-part"
                    href="#"
                    class="nav-btn nav-prev"
                    title="Previous (Page Up or Ctrl+Left Arrow)"
                    @click="getPrevious"
                >
                    <i class="fas fa-angle-right" />
                </a>
                <a
                    v-else-if="readDirection != 'rtl' && nextPart"
                    id="next-part"
                    href="#"
                    class="nav-btn nav-next"
                    title="Next (Page Down or Ctrl+Right Arrow)"
                    @click="getNext"
                >
                    <i class="fas fa-angle-right" />
                </a>
            </div>
        </div>
        <div
            v-else
            class="row marginless"
        >
            <!-- Vue ignores the key of keep-alive, so it needs a parent with a key -->
            <div
                v-for="(panel, index) in editorPanels"
                :key="panel"
                class="editor-panel"
            >
                <keep-alive>
                    <component
                        :is="getComponent(panel)"
                        v-if="partsLoaded"
                        :panel-index="index"
                        :fullsizeimage="fullsizeimage"
                        :legacy-mode-enabled="legacyModeEnabled"
                        :disabled="isWorking || !!taskRunning"
                    />
                </keep-alive>
            </div>
            <EditorTaskOverlay v-if="partsLoaded" />
        </div>
    </div>
</template>

<script>
import { mapActions, mapState } from "vuex";
import EditorGlobalToolbar from "../components/EditorGlobalToolbar/EditorGlobalToolbar.vue";
import EditorTaskOverlay from "./EditorTaskOverlay/EditorTaskOverlay.vue";
import OverviewPanel from "./OverviewPanel/OverviewPanel.vue";
import SourcePanel from "./SourcePanel.vue";
import SegPanel from "./SegPanel.vue";
import VisuPanel from "./VisuPanel.vue";
import DiploPanel from "./DiploPanel.vue";
import PartMetadataPanel from "./PartMetadataPanel.vue";

export default {
    components: {
        DiploPanel,
        EditorGlobalToolbar,
        EditorTaskOverlay,
        OverviewPanel,
        PartMetadataPanel,
        SegPanel,
        SourcePanel,
        VisuPanel,
    },
    props: {
        /**
         * Whether or not legacy mode is enabled by the user.
         */
        legacyModeEnabled: {
            type: Boolean,
            required: true,
        },
    },
    data: function() {
        return {
            // eslint-disable-next-line no-undef
            zoom: new WheelZoom({
                legacyModeEnabled: this.legacyModeEnabled,
                getActiveTool: this.getActiveTool,
            }),
            fullsizeimage: false,
            isWorking: false,
            // tool to go back to when Space is released (null: not panning with Space)
            toolBeforeSpacePan: null,
        };
    },
    computed: {
        ...mapState({
            activeTool: (state) => state.globalTools.activeTool,
            blockShortcuts: (state) => state.document.blockShortcuts,
            editorPanels: (state) => state.document.editorPanels,
            image: (state) => state.parts.image,
            nextPart: (state) => state.parts.next,
            partsLoaded: (state) => state.parts.loaded,
            prevPart: (state) => state.parts.previous,
            readDirection: (state) => state.document.readDirection,
            visiblePanels: (state) => state.document.visible_panels,
            segmentationToken: (state) => state.document.segmentationToken,
        }),
        // a task running on the image (new UI): editing is locked until it's done
        taskRunning() {
            return this.legacyModeEnabled ? null : this.$store.getters["partTasks/running"];
        },
    },
    created() {
        document.addEventListener("keydown", async function(event) {
            if (this.blockShortcuts) return;
            const { key, ctrlKey } = event;
            switch (key.toLowerCase()) {
                case "backspace":
                    // reset zoom (legacy UI)
                    if (this.legacyModeEnabled && ctrlKey) {
                        this.zoom.reset();
                    }
                    break;
                case "s":
                    // select tool (Cmd/Ctrl+S is "save": Editor.vue)
                    if (!this.legacyModeEnabled && !ctrlKey && !event.metaKey) {
                        this.setActiveTool("select");
                    }
                    break;
                case "p":
                    // pan tool
                    if (!this.legacyModeEnabled) {
                        this.setActiveTool("pan");
                    }
                    break;
                case " ":
                    // hold Space to pan, whatever tool is selected (new ui)
                    if (!this.legacyModeEnabled && this.spacePans(event)) {
                        event.preventDefault();
                        if (!event.repeat && this.activeTool !== "pan") {
                            this.toolBeforeSpacePan = this.activeTool;
                            this.setActiveTool("pan");
                        }
                    }
                    break;
                case "0":
                    // reset zoom (new ui)
                    if (!this.legacyModeEnabled && ctrlKey) {
                        event.preventDefault();
                        this.zoom.reset();
                    }
                    break;
                case "-":
                    // zoom out (new ui)
                    if (!this.legacyModeEnabled && ctrlKey) {
                        event.preventDefault();
                        this.zoom.zoomOut();
                    }
                    break;
                case "=":
                    // zoom in (new ui)
                    if (!this.legacyModeEnabled && ctrlKey) {
                        event.preventDefault();
                        this.zoom.zoomIn();
                    }
                    break;
                case ".":
                    // rotate CW
                    if (!this.legacyModeEnabled && ctrlKey) {
                        await this.onRotate(90);
                    }
                    break;
                case ",":
                    // rotate CCW
                    if (!this.legacyModeEnabled && ctrlKey) {
                        await this.onRotate(270);
                    }
                    break;
                default:
                    break;
            }
        }.bind(this));
        // releasing Space (or leaving the window while holding it) ends panning
        document.addEventListener("keyup", (event) => {
            if (event.key === " " && this.toolBeforeSpacePan !== null) {
                event.preventDefault();
                this.endSpacePan();
            }
        });
        window.addEventListener("blur", () => this.endSpacePan());

        // load the full size image when we reach a scale > some threshold in the largest zoomTarget
        this.zoom.events.addEventListener("wheelzoom.updated", function(_ev) {
            var full_size_scale_threshold = 0.75;
            if (this.partsLoaded && !this.fullsizeimage && this.zoom.targets.length) {
                var largestTarget = this.zoom.targets.reduce(
                    (max, target) => max.container.clientWidth > target.container.clientWidth
                        ? max
                        : target,
                );
                let ratio = largestTarget.container.clientWidth / this.image.size[0];
                if (this.zoom.scale * ratio > full_size_scale_threshold) {
                    this.prefetchImage(this.image.uri, function() {
                        this.fullsizeimage = true;
                    }.bind(this));
                }
            }
        }.bind(this));
    },
    methods: {
        ...mapActions("parts", ["loadPart", "rotate"]),
        ...mapActions("globalTools", ["toggleTool", "setActiveTool"]),
        /**
         * Space pans unless it is meant for the focused element: typing in a
         * field, or pressing a control reached with the keyboard.
         */
        spacePans(event) {
            const el = event.target;
            if (!(el instanceof Element) || el === document.body) return true;
            const typing = "input, textarea, select, " +
                "[contenteditable]:not([contenteditable='false'])";
            if (el.closest(typing)) return false;
            return !el.matches(":focus-visible");
        },
        endSpacePan() {
            if (this.toolBeforeSpacePan === null) return;
            // keep a tool picked while panning (e.g. with S or P)
            if (this.activeTool === "pan") {
                this.setActiveTool(this.toolBeforeSpacePan);
            }
            this.toolBeforeSpacePan = null;
        },
        prefetchImage(src, callback) {
            // It is the panel's responsibility to call this!
            let img = new Image();
            img.addEventListener("load", function() {
                if (callback) callback(src);
                img.remove();
            }.bind(this));
            img.src = src;
        },
        resetZoom() {
            this.zoom.reset();
        },
        zoomIn() {
            this.zoom.zoomIn();
        },
        zoomOut() {
            this.zoom.zoomOut();
        },
        async getPrevious() {
            await this.loadPart("previous");
        },
        async getNext() {
            await this.loadPart("next");
        },
        /**
         * helper method to read tool state from inside Wheelzoom
         */
        getActiveTool() {
            return this.activeTool;
        },
        /**
         * Rotate the current part by `angle` degrees
         * @param {Number} angle The angle to rotate, in degrees
         */
        async onRotate(angle) {
            if (this.taskRunning) return;
            try {
                this.isWorking = true;
                await this.rotate(angle);
            } catch (error) {
                this.addError(error);
            }
            this.isWorking = false;
        },
        /**
         * Get the correct component by panel name
         * @param {String} panel Panel name
         */
        getComponent(panel) {
            switch (panel) {
                case "segmentation":
                    return SegPanel;
                case "visualisation":
                    return VisuPanel;
                case "diplomatic":
                    return DiploPanel;
                case "source":
                    return SourcePanel;
                case "elements":
                    return OverviewPanel;
            }
        }
    }
}
</script>
