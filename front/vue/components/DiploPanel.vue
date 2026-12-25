<template>
    <div
        id="diplo-panel"
        class="col panel"
    >
        <div
            v-if="legacyModeEnabled"
            class="tools"
        >
            <i
                title="Text Panel"
                class="panel-icon fas fa-list-ol"
            />
            <i
                id="save-notif"
                ref="saveNotif"
                title="There is content waiting to be saved (don't leave the page)"
                class="notice fas fa-save hide"
            />
            <button
                id="sortMode"
                ref="sortMode"
                title="Toggle sorting mode."
                class="btn btn-sm ml-3 btn-info fas fa-sort"
                autocomplete="off"
                :disabled="isVKEnabled"
                @click="toggleSort"
            />

            <button
                class="btn btn-sm ml-2"
                :class="{'btn-info': isVKEnabled, 'btn-outline-info': !isVKEnabled}"
                title="Toggle Virtual Keyboard for this document."
                @click="toggleVK"
            >
                <i class="fas fa-keyboard" />
            </button>

            <div
                v-for="(typo, idx) in groupedTaxonomies"
                :key="idx"
                class="btn-group taxo-group ml-2 mr-1"
            >
                <button
                    v-for="taxo in typo"
                    :id="'anno-taxo-' + taxo.pk"
                    :key="taxo.pk"
                    :data-taxo="taxo"
                    :title="taxo.name"
                    class="btn btn-sm btn-outline-info"
                    autocomplete="off"
                    @click="toggleTaxonomy(taxo)"
                >
                    {{ taxo.abbreviation ? taxo.abbreviation : taxo.name }}
                </button>
            </div>
        </div>
        <EditorToolbar
            v-else
            panel-type="diplomatic"
            :disabled="disabled"
            :panel-index="panelIndex"
        >
            <template #editor-tools-center>
                <div class="escr-editortools-paneltools">
                    <!-- transcription switcher -->
                    <TranscriptionDropdown
                        :disabled="disabled"
                    />

                    <!-- Copy the current layer into another one -->
                    <VDropdown
                        theme="escr-tooltip-small"
                        placement="bottom"
                        :distance="8"
                        :triggers="['hover']"
                    >
                        <EscrButton
                            color="text"
                            aria-label="Copy layer"
                            :disabled="disabled"
                            :on-click="openCopyModal"
                        >
                            <template #button-icon>
                                <CopyIcon />
                            </template>
                        </EscrButton>
                        <template #popper>
                            Copy layer
                        </template>
                    </VDropdown>

                    <!-- Line reordering -->
                    <VDropdown
                        theme="escr-tooltip-small"
                        placement="bottom"
                        :distance="8"
                        :triggers="['hover']"
                    >
                        <ToggleButton
                            color="secondary"
                            class="sort-mode-toggle"
                            :checked="isSortModeEnabled"
                            :disabled="disabled || isVKEnabled"
                            :on-change="toggleSort"
                        >
                            <template #button-icon>
                                <LineOrderingIcon />
                            </template>
                        </ToggleButton>
                        <template #popper>
                            Line ordering mode
                        </template>
                    </VDropdown>

                    <!-- Regions mode -->
                    <VDropdown
                        v-if="isSortModeEnabled"
                        theme="escr-tooltip-small"
                        placement="bottom"
                        :distance="8"
                        :triggers="['hover']"
                    >
                        <ToggleButton
                            color="secondary"
                            :checked="isRegionsModeEnabled"
                            :disabled="disabled"
                            :on-change="toggleRegions"
                        >
                            <template #button-icon>
                                <RegionsIcon />
                            </template>
                        </ToggleButton>
                        <template #popper>
                            Show/hide regions
                        </template>
                    </VDropdown>

                    <i
                        id="save-notif"
                        ref="saveNotif"
                        title="There is content waiting to be saved (don't leave the page)"
                        class="notice fas fa-save hide new-section"
                    />

                    <!-- Virtual keyboard -->
                    <div class="vk-container">
                        <VDropdown
                            theme="escr-tooltip-small"
                            placement="bottom"
                            :distance="8"
                            :triggers="['hover']"
                        >
                            <ToggleButton
                                :checked="isVKEnabled"
                                :disabled="disabled || isSortModeEnabled"
                                :on-change="toggleVK"
                            >
                                <template #button-icon>
                                    <KeyboardIcon />
                                </template>
                            </ToggleButton>
                            <template #popper>
                                Virtual keyboard
                            </template>
                        </VDropdown>
                    </div>
                </div>
            </template>
        </EditorToolbar>
        <div
            v-if="!legacyModeEnabled &&
                !isRegionsModeEnabled && (
                    annotationTaxonomies &&
                    annotationTaxonomies.text &&
                    annotationTaxonomies.text.length > 0
                )"
            ref="annotationToolbar"
            class="escr-annotation-toolbar"
        >
            <div
                v-for="(typo, idx) in groupedTaxonomies"
                :key="idx"
                class="escr-anno-group"
            >
                <VDropdown
                    v-for="taxo in typo"
                    :key="taxo.pk"
                    theme="escr-tooltip-small"
                    placement="bottom"
                    :distance="8"
                    :triggers="['hover']"
                >
                    <button
                        :id="'anno-taxo-' + taxo.pk"
                        :style="{ '--taxo-color': taxo.marker_detail }"
                        :class="{
                            'escr-anno-pill': true,
                            'selected': currentTaxonomy == taxo,
                            'done': doneTaxonomy === taxo.pk,
                        }"
                        :aria-pressed="String(currentTaxonomy == taxo)"
                        autocomplete="off"
                        @mousedown="keepTextSelection"
                        @click="() => onTaxonomyClick(taxo)"
                    >
                        {{ taxo.abbreviation ? taxo.abbreviation : taxo.name }}
                    </button>
                    <template #popper>
                        {{ taxo.name }}
                    </template>
                </VDropdown>
            </div>
            <span
                v-if="currentTaxonomy"
                class="escr-anno-hint"
            >
                Select text to mark it as {{ currentTaxonomy.name }}
            </span>
        </div>
        <div
            v-if="legacyModeEnabled || !isRegionsModeEnabled"
            ref="contentContainer"
            :class="'content-container ' + readDirection"
        >
            <div>
                <DiploLine
                    v-for="line in allLines"
                    ref="diploLineComponents"
                    :key="'DL' + line.pk"
                    :line="line"
                    :ratio="ratio"
                />
            </div>

            <!--adding a class to get styles for ttb direction:-->
            <div
                id="diplomatic-lines"
                ref="diplomaticLines"
                :class="{ [mainTextDirection]: true, sortmode: isSortModeEnabled }"
                :contenteditable="!isSortModeEnabled"
                autocomplete="off"
                @keydown="onKeyPress"
                @keyup="constrainLineNumber"
                @input="changed"
                @focusin="startEdit"
                @focusout="stopEdit"
                @paste="onPaste"
                @mousemove="showOverlay"
                @mouseleave="hideOverlay"
            />
        </div>
        <div
            v-else
            ref="contentContainer"
            :class="{
                'content-container': true,
                'escr-diplo-container': true,
                [readDirection]: true,
                sortmode: true,
            } "
        >
            <details
                v-for="(region, idx) in linesByRegion.filter(
                    (r) => r.lines && r.lines.some((l) => l.currentTrans)
                )"
                :key="`diplo-region-${region.pk}-${idx}`"
                open
            >
                <summary
                    :draggable="true"
                    @dragstart="(e) => handleRegionDragStart(e, region)"
                    @dragend="handleRegionDragEnd"
                >
                    <span>{{ region.type || "Region (no type)" }}</span>
                    <ChevronDownIcon aria-hidden="true" />
                </summary>
                <ol
                    class="escr-lines-region sortmode"
                    autocomplete="off"
                    :dir="mainTextDirection.includes('rl') ? 'rtl' : 'ltr'"
                    :start="region.lines[0].order + 1"
                >
                    <GroupedLine
                        v-for="line in region.lines"
                        ref="diploLineComponents"
                        :key="`diplo-line-${line.pk}`"
                        :class="{selected: selectedLines.includes(line.pk)}"
                        :line="line"
                        :move-lines="moveLines"
                        :ratio="ratio"
                        :select-line="(evt) => handleSelectLine(evt, line.pk)"
                        :selected-lines="selectedLines"
                        :sort-mode="true"
                    />
                </ol>
            </details>
        </div>
    </div>
</template>

<script>
import { nextTick } from "vue";
import { fitKeyboardOnFocus } from "./VirtualKeyboard/fitKeyboard";
import { withVirtualKeyboard } from "./VirtualKeyboard/loadKeyboard";
import { mapActions, mapMutations, mapState } from "vuex";
import { Dropdown as VDropdown } from "floating-vue";
import { Recogito } from "@recogito/recogito-js";
import { debounce, groupBy } from "lodash";
import { BasePanel , AnnoPanel, textPositionSelector } from "../../src/editor/mixins.js";
import EscrButton from "./Button/Button.vue";
import DiploLine from "./DiploLine.vue";
import EditorToolbar from "./EditorToolbar/EditorToolbar.vue";
import GroupedLine from "../components/GroupedLine/GroupedLine.vue";
import ToggleButton from "./ToggleButton/ToggleButton.vue";
import TranscriptionDropdown from "./EditorTranscriptionDropdown/EditorTranscriptionDropdown.vue";
import "../components/Common/Annotation.css";
import { ArrowDownUp, ChevronDown, Copy, Keyboard, LayoutTemplate } from "lucide";
import lucideIcon from "./Icons/Lucide/lucideIcon";

const ChevronDownIcon = lucideIcon(ChevronDown);
const CopyIcon = lucideIcon(Copy);
const KeyboardIcon = lucideIcon(Keyboard);
const LineOrderingIcon = lucideIcon(ArrowDownUp);
const RegionsIcon = lucideIcon(LayoutTemplate);

export default {
    components: {
        ChevronDownIcon,
        CopyIcon,
        DiploLine,
        EditorToolbar,
        EscrButton,
        GroupedLine,
        KeyboardIcon,
        LineOrderingIcon,
        RegionsIcon,
        ToggleButton,
        TranscriptionDropdown,
        VDropdown,
    },
    mixins: [BasePanel, AnnoPanel],
    data() {
        return {
            updatedLines : [],
            createdLines : [],
            movedLines:[],
            isVKEnabled: false,
            isRegionsModeEnabled: false,
            isSortModeEnabled: false,
            selectedLines: [],
            selectionAnchor: null,
        };
    },
    computed: {
        ...mapState({
            allLines: (state) => state.lines.all,
            allRegions: (state) => state.regions.all,
            allTextAnnotations: (state) => state.textAnnotations.all,
            annotationTaxonomies: (state) => state.document.annotationTaxonomies,
            documentId: (state) => state.document.id,
            enabledVKs: (state) => state.document.enabledVKs,
            mainTextDirection: (state) => state.document.mainTextDirection,
            readDirection: (state) => state.document.readDirection,
            selectedTranscription: (state) => state.transcriptions.selectedTranscription,
            transcriptionsLoaded: (state) => state.transcriptions.transcriptionsLoaded,
            partsLoaded: (state) => state.parts.loaded,
        }),
        groupedTaxonomies() {
            return groupBy(
                this.annotationTaxonomies.text,
                (taxo) => taxo.typology && taxo.typology.name,
            );
        },
        /**
         * New UI: Group lines into arrays by region, then return regions in order.
         */
        linesByRegion() {
            const regions = [];
            let lastRegion = null;
            // loop through all lines until we encounter the beginning of each region
            this.allLines.forEach((line, i) => {
                if (lastRegion && lastRegion.pk !== line.region) {
                    // new region: push the last one to the array and set lastRegion to null
                    regions.push(lastRegion);
                    lastRegion = null;
                }
                if (!lastRegion) {
                    // find new region in allRegions and create its structure
                    let foundRegion = this.allRegions.find((r) => r.pk === line.region);
                    lastRegion = {
                        lines: [line],
                        pk: line.region,
                        type: foundRegion?.type,
                        typology: foundRegion?.typology,
                    };
                } else {
                    // still the same region: add the line to it
                    lastRegion["lines"].push(line);
                }
                if (i === this.allLines.length - 1) {
                    // at the end of the list of all lines, push the last region to the array
                    regions.push(lastRegion);
                }
            });
            return regions;
        },
    },
    watch: {
        partsLoaded(isLoaded) {
            if (!isLoaded) {
                // changed page probably
                this.empty();
            }
        },
        enabledVKs() {
            const isVKEnabled = this.enabledVKs.indexOf(this.documentId) != -1;
            // the line modal can switch it
            if (isVKEnabled != this.isVKEnabled) {
                this.isVKEnabled = isVKEnabled;
                this.applyVK();
            }
        },
        transcriptionsLoaded(isLoaded) {
            if (isLoaded === true) {
                this.loadAnnotations();
            }
        },
        async isRegionsModeEnabled(isEnabled) {
            // reset selected lines on regions mode toggle
            this.selectedLines = [];
            if (!isEnabled) {
                // recreate Sortable component for old (non-regions) sort mode
                // also reinitialize recogito and annotations
                this.$nextTick(async () => {
                    const vm = this;
                    this.sortable = window.Sortable.create(this.$refs.diplomaticLines, {
                        disabled: !this.isSortModeEnabled,
                        multiDrag: true,
                        multiDragKey : "Meta",
                        selectedClass: "selected",
                        ghostClass: "ghost",
                        dragClass: "info",
                        animation: 150,
                        onEnd: ((evt) => {
                            vm.onDraggingEnd(evt);
                        }).bind(this),
                    });
                    // reset recogito app container element
                    this.anno._appContainerEl = this.$refs.contentContainer;
                    await this.loadAnnotations();
                });
            }
            this.$nextTick(() => this.recalculatePanelHeight())
        },
        isSortModeEnabled(isEnabled) {
            // reset selected lines on sort mode toggle
            this.selectedLines = [];
            if (!isEnabled) {
                // regions mode may only be active when sort mode is also active
                this.isRegionsModeEnabled = false;
            }
        },
        async annotationTaxonomies() {
            // reload text annotations on taxonomy update (i.e. colors)
            await this.loadAnnotations();
        },
    },

    created() {
        // pks of the annotations which have been highlighted in the text
        this.shownAnnotations = new Set();
        // vue.js quirck, have to dynamically create the event handler
        // call save every 10 seconds after last change
        this.debouncedSave = debounce(function() {
            this.save();
        }.bind(this), 10000);
        this.unsubscribeActions = this.$store.subscribeAction({
            after: ({ type }) => {
                // an edit in the line dialog, joined or deleted lines
                if ([
                    "transcriptions/updateContent",
                    "lines/merge",
                    "lines/bulkDelete",
                ].includes(type)) this.reloadAnnotations();
            },
        });
    },

    mounted() {
        if (this.legacyModeEnabled) {
            // fix the original width so that when content texts are loaded/page refreshed with
            // diplo panel, the panel width won't be bigger than other, especially for ttb text:
            const clientWidth = document.querySelector("#diplo-panel").clientWidth;
            document.querySelector("#diplo-panel").style.width = `${clientWidth}px`;
        } else if (this.$refs.annotationToolbar && this.$refs.contentContainer) {
            // ensure panel height takes anno toolbar into account, and does so again on resize
            this.recalculatePanelHeight();
            window.addEventListener("resize", this.recalculatePanelHeight);
        }
        nextTick(function() {
            var vm = this;
            vm.sortable = window.Sortable.create(this.$refs.diplomaticLines, {
                disabled: true,
                multiDrag: true,
                multiDragKey : "Meta",
                selectedClass: "selected",
                ghostClass: "ghost",
                dragClass: "info",
                animation: 150,
                onEnd: function(evt) {
                    vm.onDraggingEnd(evt);
                }
            });

            // update heights and set ratio
            this.refresh();
        }.bind(this));

        this.initAnnotations();

        this.isVKEnabled = this.enabledVKs.indexOf(this.documentId) != -1 || false;
        this.$refs.diplomaticLines.addEventListener("copy", this.handleCopy);
        // new UI Cmd/Ctrl+S (Editor.vue): save the pending edits now
        document.addEventListener("escr:save-now", this.saveNow);
    },

    beforeDestroy() {
        this.unsubscribeActions();
        document.removeEventListener("escr:save-now", this.saveNow);
        window.removeEventListener("resize", this.recalculatePanelHeight);
        document.removeEventListener("selectionchange", this.markCurrentLine);
        if (this.$refs.diplomaticLines) {
            this.$refs.diplomaticLines.removeEventListener("copy", this.handleCopy);
        }
    },
    methods: {
        ...mapActions("globalTools", ["openModal"]),
        ...mapActions("textAnnotations", {
            createTextAnnotation: "create",
            deleteTextAnnotation: "delete",
            fetchTextAnnotations: "fetch",
            updateTextAnnotation: "update",
        }),
        ...mapMutations("document", ["setBlockShortcuts"]),
        ...mapMutations("lines", ["setIsDragging"]),

        empty() {
            this.anno.clearAnnotations();
            while (this.$refs.diplomaticLines && this.$refs.diplomaticLines.hasChildNodes()) {
                this.$refs.diplomaticLines.removeChild(this.$refs.diplomaticLines.lastChild);
            }
        },

        getAPITextAnnotationBody(annotation, offsets) {
            var body = this.getAPIAnnotationBody(annotation);
            let total = 0;
            // in the order of the text: the components keep the order of their creation
            for (const el of this.$refs.diplomaticLines.children) {
                let content = el.textContent;
                if (!body.start_line && total+content.length > offsets.start) {
                    body.start_line = Number(el.dataset.linePk);
                    body.start_offset = offsets.start - total;
                }
                if (!body.end_line && total+content.length >= offsets.end) {
                    body.end_line = Number(el.dataset.linePk);
                    body.end_offset = offsets.end - total;
                }
                if(body.start_line && body.end_line) break;
                total += content.length;
            }
            return body;
        },

        makeTaxonomiesStyles() {
            var hexToRGB = function(hex) {
                var result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex);
                return result
                    ? [
                        parseInt(result[1], 16), parseInt(result[2], 16), parseInt(result[3], 16)
                    ]
                    : null;
            };

            let style = document.createElement("style");
            style.type = "text/css";
            style.id = "anno-text-taxonomies-styles";
            document.getElementsByTagName("head")[0].appendChild(style);
            // dynamically creates a class for each taxonomies
            this.annotationTaxonomies.text.forEach((taxo) => {
                let className = "anno-" + taxo.pk;
                if (taxo.marker_type == "Background Color") {
                    let rgb = hexToRGB(taxo.marker_detail);
                    style.innerHTML += `\n.${className}{
                        background-color: rgba(${rgb[0]},${rgb[1]},${rgb[2]}, 0.2);
                        border-bottom: 2px solid ${taxo.marker_detail};
                    }`;
                } else if (taxo.marker_type == "Text Color") {
                    style.innerHTML += `\n.${className}{
                        background-color: white; border-bottom: none; color: ${taxo.marker_detail};
                    }`;
                } else if (taxo.marker_type == "Bold") {
                    style.innerHTML += `\n.${className}{
                        background-color: white; border-bottom: none; font-weight: bold;
                    }`;
                } else if (taxo.marker_type == "Italic") {
                    style.innerHTML += `\n.${className} {
                        background-color: white; border-bottom: none; font-style: italic;
                    }`;
                }
            });
        },

        /**
         * The position in the text of this panel. The one of the server is wrong as long
         * as the lines here don't have its order, as after joining lines.
         */
        getTextPosition(line, offset) {
            let position = 0;
            for (const el of this.$refs.diplomaticLines.children) {
                const length = el.textContent.length;
                if (el.dataset.linePk == line) return position + Math.min(offset, length);
                position += length;
            }
            return null;
        },

        async loadAnnotations() {
            if (
                this.legacyModeEnabled &&
                document.getElementById("anno-text-taxonomies-styles") == null
            )
                this.makeTaxonomiesStyles();

            let annos = await this.fetchTextAnnotations();
            annos.forEach(function(annotation) {
                let data = annotation.as_w3c;
                data.id = annotation.pk;
                data.taxonomy = this.annotationTaxonomies.text.find(
                    (e) => e.pk == annotation.taxonomy
                );
                if (!this.isRegionsModeEnabled) {
                    const start = this.getTextPosition(
                        annotation.start_line, annotation.start_offset,
                    );
                    const end = this.getTextPosition(annotation.end_line, annotation.end_offset);
                    if (start !== null && end !== null) {
                        data.target.selector = { type: "TextPositionSelector", start, end };
                    }
                    this.anno.addAnnotation(data);
                }
            }.bind(this));
            this.removeEmptyHighlights();
            this.shownAnnotations = new Set(this.anno.getAnnotations().map((a) => a.id));
        },
        textAnnoFormatter (annotation) {
            const anno = annotation.underlying;
            if (this.legacyModeEnabled) {
                const className = "anno-" + (
                    anno.taxonomy != undefined && anno.taxonomy.pk || this.currentTaxonomy.pk
                );
                return className;
            } else {
                const color = anno?.taxonomy?.marker_detail || this.currentTaxonomy.marker_detail;
                /**
                 *  TODO: all annotations get underlines
                 *  text-decoration: underline 3px ${color};
                 *  text-underline-position: under;
                 */
                let style = `
                    background-color: transparent;
                    border-bottom: none;
                `;
                switch (anno?.taxonomy?.marker_type || this.currentTaxonomy.marker_type) {
                    case "Background Color":
                        style = `${style} background-color: ${color}33;`;
                        // TODO: remove below when doubling bug is fixed
                        style = `${style} border-bottom: 2px solid ${color};`;
                        break;
                    case "Text Color":
                        style = `${style} color: ${color};`
                        break;
                    case "Bold":
                        style = `${style} font-weight: bold;`;
                        break;
                    case "Italic":
                        style = `${style} font-style: italic;`;
                        break;
                    default:
                        break;
                }
                return { style };
            }
        },
        initAnnotations() {
            this.anno = new Recogito({
                content: this.$refs.contentContainer,
                allowEmpty: true,
                readOnly: true,
                widgets: [],
                disableEditor: false,
                formatter: this.textAnnoFormatter.bind(this),
            });

            this.isEditorOpen = false;
            const editorOpenObserver = function(mutationsList) {
                // let's hope for no race condition with the contenteditable focusin/out...
                for (let mutation of mutationsList) {
                    if (mutation.addedNodes.length) {
                        this.isEditorOpen = true;
                        this.setBlockShortcuts(true);
                    } else if (mutation.removedNodes.length) {
                        this.isEditorOpen = false;
                        this.setBlockShortcuts(false);
                    }
                }
            }.bind(this);
            const editorObserver = new MutationObserver(editorOpenObserver);
            editorObserver.observe(this.anno._appContainerEl, {childList: true});

            this.anno.on("createAnnotation", async function(annotation) {
                annotation.taxonomy = this.currentTaxonomy;
                let offsets = textPositionSelector(annotation.target.selector);
                let body = this.getAPITextAnnotationBody(annotation, offsets);
                body.transcription = this.selectedTranscription;
                const newAnno = await this.createTextAnnotation(body);
                // replace the annotation which recogito has added with a temporary id
                this.anno.removeAnnotation(annotation);
                // updates actual object (annotation is just a copy)
                annotation.id = newAnno.pk;
                this.anno.addAnnotation(annotation);
                this.shownAnnotations.add(newAnno.pk);
                this.finishTaxonomy();
            }.bind(this));

            this.anno.on("updateAnnotation", function(annotation) {
                let offsets = textPositionSelector(annotation.target.selector);
                let body = this.getAPITextAnnotationBody(annotation, offsets);
                body.id = annotation.id;
                this.updateTextAnnotation(body);
                this.finishTaxonomy();
            }.bind(this));

            this.anno.on("selectAnnotation", function(annotation) {
                if (annotation.taxonomy && this.currentTaxonomy != annotation.taxonomy) {
                    this.toggleTaxonomy(annotation.taxonomy);
                }
            }.bind(this));

            this.anno.on("deleteAnnotation", function(annotation) {
                this.deleteTextAnnotation(annotation.id);
                this.finishTaxonomy(false);
            }.bind(this));

            this.anno.on("cancelSelected", function() {
                this.finishTaxonomy(false);
            }.bind(this));
        },

        toggleSort() {
            this.isSortModeEnabled = !this.isSortModeEnabled;
            if (this.isSortModeEnabled) {
                if (this.$refs.diplomaticLines)
                    this.$refs.diplomaticLines.contentEditable = "false";
                if (this.$refs.sortMode) {
                    this.$refs.sortMode.classList.remove("btn-info");
                    this.$refs.sortMode.classList.add("btn-success");
                }
                this.sortable.option("disabled", false);
            } else {
                if (this.$refs.diplomaticLines)
                    this.$refs.diplomaticLines.contentEditable = "true";
                this.sortable.option("disabled", true);
                if (this.$refs.sortMode) {
                    this.$refs.sortMode.classList.remove("btn-success");
                    this.$refs.sortMode.classList.add("btn-info");
                }
            }
        },

        /**
         * The server has moved the annotations of a line which was changed outside of
         * this panel. Its positions only fit the text if there are no unsaved changes.
         */
        async reloadAnnotations() {
            if (this.isRegionsModeEnabled) return;
            this.debouncedSave.cancel();
            await this.save();
            await this.loadAnnotations();
        },

        /**
         * Recogito adds an empty highlight at the end of the previous line if an annotation
         * starts at the beginning of a line. Text typed there would belong to the annotation.
         */
        removeEmptyHighlights() {
            this.$refs.contentContainer?.querySelectorAll(".r6o-annotation").forEach((el) => {
                if (!el.textContent) el.remove();
            });
        },

        /**
         * Returns the API data of all annotations whose position has changed.
         */
        recalculateAnnotationSelectors() {
            const moved = [];
            for (let anno of this.anno.getAnnotations()) {
                // not saved yet
                if (!this.shownAnnotations.has(anno.id)) continue;
                let annoEls = document.querySelectorAll('.r6o-annotation[data-id="'+anno.id+'"]');

                if (!annoEls.length) continue;

                let range = document.createRange();
                range.setStart(annoEls[0], 0);
                const lastEl = annoEls[annoEls.length-1];
                range.setEnd(lastEl, lastEl.childNodes.length);
                let rangeBefore = document.createRange();
                rangeBefore.setStart(this.$refs.contentContainer, 0);
                rangeBefore.setEnd(range.startContainer, range.startOffset);
                let quote = range.toString();
                let oldSelector = textPositionSelector(anno.target.selector);
                let oldStart = oldSelector && oldSelector.start;
                let oldEnd = oldSelector && oldSelector.end;
                let start = rangeBefore.toString().length;
                let end = start + quote.length;
                anno.target.selector = {
                    type: "TextPositionSelector",
                    start: start,
                    end: end
                };

                let body = this.getAPITextAnnotationBody(anno, anno.target.selector);
                body.id = anno.id;
                if (oldStart != start || oldEnd != end) {
                    moved.push(body);
                }
            }
            return moved;
        },

        changed() {
            this.$refs.saveNotif.classList.remove("hide");
            this.debouncedSave();
        },

        /** Saves the pending edits now, not when the delay runs out. */
        saveNow() {
            if (this.debouncedSave) this.debouncedSave.flush();
        },

        openCopyModal() {
            // save pending edits so they get copied too
            this.debouncedSave.flush();
            this.openModal("copyTranscription");
        },

        appendLine(pos, linePk) {
            if (this.isRegionsModeEnabled) {
                // regions mode: just append an LI element to the final region
                const li = document.createElement("li");
                const lastRegion = this.$refs.contentContainer.querySelector(
                    "details:last-of-type ol"
                );
                lastRegion.appendChild(li);
            } else {
                // non-regions mode: append a DIV element to the end of the list (or position)
                let div = document.createElement("div");
                if (linePk !== undefined && linePk !== null) {
                    div.setAttribute("data-line-pk", linePk);
                }
                div.appendChild(document.createElement("br"));
                if (pos === undefined) {
                    this.$refs.diplomaticLines.appendChild(div);
                } else {
                    this.$refs.diplomaticLines.insertBefore(div, pos);
                }
                if (this.isVKEnabled) {
                    this.activateVK(div);
                }
                return div;
            }
        },

        /**
         * Puts the elements of the lines in the order of the lines in the store.
         */
        sortLineElements() {
            const container = this.$refs.diplomaticLines;
            const elements = new Map(
                Array.from(container.children).map((el) => [el.getAttribute("data-line-pk"), el]),
            );
            let position = 0;
            this.allLines.forEach((line) => {
                const el = elements.get(String(line.pk));
                if (!el) return;
                if (container.children[position] !== el) {
                    container.insertBefore(el, container.children[position]);
                }
                position++;
            });
        },

        constrainLineNumber() {
            // Removes any rogue 'br' added by the browser
            const diploLines = this.$refs.diplomaticLines;
            const linesContainer = this.$refs.contentContainer;
            let regions = [];
            if (this.isRegionsModeEnabled) {
                regions = linesContainer.querySelectorAll("ol");
                regions.forEach((region) => region.querySelectorAll(":scope > br").forEach(
                    (n) => n.remove(),
                ));
            } else {
                diploLines.querySelectorAll(":scope > br").forEach((n) => n.remove());
            }

            if (this.isRegionsModeEnabled) {
                // Add lines until we have enough of them
                let lineCount = linesContainer.querySelectorAll("li").length;
                for (let newLines = 0; newLines < this.allLines.length - lineCount; newLines++) {
                    this.appendLine();
                }
                // need to add/remove danger indicators
                for (let i = 0; i < linesContainer.querySelectorAll("li").length; i++) {
                    let line = linesContainer.querySelectorAll("li")[i];
                    if (i < this.allLines.length) {
                        line.classList.remove("alert-danger");
                        line.setAttribute("title", "");
                    } else if (i >= this.allLines.length) {
                        line.classList.add("alert-danger");
                        line.setAttribute("title", "Line not present in segmentation");
                    }
                }
            } else {
                // Add lines until we have enough of them
                while (diploLines.childElementCount < this.allLines.length) {
                    const index = diploLines.childElementCount;
                    const line = this.allLines[index];
                    this.appendLine(null, line.pk);
                }
                // need to add/remove danger indicators
                for (let i = 0; i < diploLines.childElementCount; i++) {
                    let line = diploLines.children[i];
                    if (i < this.allLines.length) {
                        line.classList.remove("alert-danger");
                        line.setAttribute("title", "");
                        // ensure existing lines have the correct data-line-pk
                        // (not while sorting: the dragged lines have moved,
                        // their text has not changed)
                        const expectedPk = this.allLines[i].pk;
                        if (!this.isSortModeEnabled
                            && line.getAttribute("data-line-pk") !== String(expectedPk)) {
                            line.setAttribute("data-line-pk", expectedPk);
                        }
                    } else {
                        if (line.textContent === "") {
                            line.remove();
                        } else {
                            line.classList.add("alert-danger");
                            line.setAttribute("title", "Line not present in segmentation");
                        }
                    }
                }
            }
        },

        startEdit() {
            this.removeEmptyHighlights();
            this.setBlockShortcuts(true);
            if (!this.legacyModeEnabled) {
                document.addEventListener("selectionchange", this.markCurrentLine);
                this.markCurrentLine();
            }
        },

        stopEdit() {
            if (!this.legacyModeEnabled) {
                document.removeEventListener("selectionchange", this.markCurrentLine);
                this.setCurrentLine(null);
            }
            if (this.isRegionsModeEnabled || !this.isEditorOpen) {
                this.setBlockShortcuts(false);
            }
            this.constrainLineNumber();
            this.save();
        },

        /** New UI: highlight the line that holds the caret. */
        markCurrentLine() {
            const node = window.getSelection()?.anchorNode;
            const el = node && (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement);
            this.setCurrentLine(el?.closest("#diplomatic-lines > div") || null);
        },

        setCurrentLine(line) {
            if (line === this.currentLineEl) return;
            this.currentLineEl?.classList.remove("escr-current-line");
            line?.classList.add("escr-current-line");
            this.currentLineEl = line;
        },

        onDraggingEnd(ev) {
            /*
               Finish dragging lines, save new positions
             */
            if(ev.newIndicies.length === 0 && ev.newIndex != ev.oldIndex) {
                // single drag: if newIndex is -1, fallback to oldIndex.
                let finalIndex = (ev.newIndex === -1 ? ev.oldIndex : ev.newIndex);
                if (finalIndex === -1)
                    console.log("fallback to old index,single drag", ev.oldIndex);
                let diploLine = this.$refs.diploLineComponents.find(
                    (dl) => dl.line.order == ev.oldIndex,
                );
                this.movedLines.push({
                    "pk": diploLine.line.pk,
                    "order": finalIndex
                });
            } else {
                // multidrag case: check each new index, and if it's -1, fallback to the old index
                for(let i=0; i< ev.newIndicies.length; i++) {
                    let newIndex = ev.newIndicies[i].index;
                    if (newIndex === -1) {
                        newIndex = ev.oldIndicies[i].index;
                    }
                    let diploLine = this.$refs.diploLineComponents.find(
                        (dl)=>dl.line.order==ev.oldIndicies[i].index
                    );
                    this.movedLines.push({
                        "pk": diploLine.line.pk,
                        "order": newIndex
                    });
                }
            }
            this.moveLines();
        },

        async moveLines(lines) {
            let movedLines = this.movedLines;
            if (lines && lines.length) movedLines = lines;
            // a move must not be sent again together with the next one
            this.movedLines = [];
            if(movedLines.length != 0) {
                try {
                    await this.$store.dispatch("lines/move", movedLines)
                } catch (err) {
                    console.log("couldn't recalculate order of line", err)
                    this.$store.dispatch("alerts/add", {
                        color: "alert",
                        message: "Could not save the new order of the lines. " +
                            "They were moved back.",
                    });
                }
            }
        },

        save() {
            /*
               if some lines are modified add them to updatedlines,
               new lines add them to createdLines then save
            */
            this.$refs.saveNotif.classList.add("hide");
            this.addToList();
            this.removeEmptyHighlights();
            // must not wait for the response, the page may have changed then
            const movedAnnotations = this.updatedLines.length && !this.isRegionsModeEnabled
                ? this.recalculateAnnotationSelectors()
                : [];
            const saving = this.bulkUpdate().then((saved) => {
                // without the new text, the new positions would be wrong
                if (!saved) return;
                return Promise.all(
                    movedAnnotations.map((annotation) => this.updateTextAnnotation(annotation)),
                );
            });
            this.bulkCreate();

            if (!this.isRegionsModeEnabled) {
                // check if some annotations were completely deleted by the erasing the text
                for (let annotation of this.allTextAnnotations) {
                    // without a highlight from the start, nothing was erased
                    if (!this.shownAnnotations.has(annotation.pk)) continue;
                    // its line was joined or deleted, the server has taken care of it
                    if (!this.$refs.diplomaticLines.querySelector(
                        `[data-line-pk="${annotation.start_line}"]`,
                    )) continue;
                    let annoEl = document.querySelector('.r6o-annotation[data-id="'+annotation.pk+'"]');
                    if (annoEl === null) this.deleteTextAnnotation(annotation.pk);
                }
            }
            return saving;
        },

        focusNextLine(sel, line) {
            let nextLine = line.nextSibling;
            if (
                this.isRegionsModeEnabled &&
                !nextLine &&
                line.parentNode.parentNode.nextSibling
            ) {
                const details = line.parentNode.parentNode.nextSibling;
                nextLine = details.querySelector("li");
            }
            if (nextLine) {
                let range = document.createRange();
                range.setStart(nextLine, 0);
                range.collapse(false);
                sel.removeAllRanges();
                const container = this.$refs.contentContainer;

                if (nextLine.offsetTop > (container.scrollTop + container.clientHeight)) {
                    nextLine.scrollIntoView(false);
                }

                sel.addRange(range);
            }
        },

        focusPreviousLine(sel, line) {
            let prevLine = line.previousSibling;
            if (
                this.isRegionsModeEnabled &&
                !prevLine &&
                line.parentNode.parentNode.previousSibling
            ) {
                const details = line.parentNode.parentNode.previousSibling;
                prevLine = details.querySelector("li:last-of-type");
            }
            if (prevLine) {
                let range = document.createRange();
                range.setStart(prevLine, 0);
                sel.removeAllRanges();

                if (prevLine.offsetTop - this.$refs.contentContainer.offsetTop <
                    this.$refs.contentContainer.scrollTop) {
                    prevLine.scrollIntoView(true);
                }

                sel.addRange(range);
            }
        },

        onKeyPress(ev) {
            // arrows  needed to avoid skipping empty lines
            if (ev.key == "ArrowDown" && !ev.shiftKey) {
                let sel = window.getSelection();
                let line = sel.anchorNode.nodeType === Node.TEXT_NODE
                    ? sel.anchorNode.parentElement
                    : sel.anchorNode;
                if (line.nodeName === "SPAN") line = line.parentNode;
                this.focusNextLine(sel, line);
                ev.preventDefault();
            } else if (ev.key == "ArrowUp" && !ev.shiftKey) {
                let sel = window.getSelection();
                let line = sel.anchorNode.nodeType === Node.TEXT_NODE
                    ? sel.anchorNode.parentElement
                    : sel.anchorNode;
                if (line.nodeName === "SPAN") line = line.parentNode;
                this.focusPreviousLine(sel, line);
                ev.preventDefault();
            }
        },

        cleanSource(dirtyText) {
            // cleanup html and possibly other tags (?)
            var tmp = document.createElement("div");
            tmp.innerHTML = dirtyText;
            let clean = tmp.textContent || tmp.innerText || "";
            tmp.remove();
            return clean;
        },

        onPaste(e) {
            // the browser must not paste the text a second time
            e.stopPropagation();
            e.preventDefault();
            const sel = window.getSelection();
            if (!sel.rangeCount) return;
            this.insertPastedText(sel, e.clipboardData.getData("text/plain"));
            this.constrainLineNumber();
        },

        /**
         * Replace the selection by text with one or more lines. The elements of the lines
         * are kept, because they contain the highlights of the annotations.
         */
        insertPastedText(sel, text) {
            const cursor = sel.getRangeAt(0);
            cursor.deleteContents();

            const { startContainer } = cursor;
            const isText = startContainer.nodeType === Node.TEXT_NODE;
            let line = (isText ? startContainer.parentNode : startContainer)
                .closest("#diplomatic-lines > div");
            if (!line) {
                // several lines were selected: join the rest of the first and the last one
                line = document.createElement("div");
                cursor.insertNode(line);
                const first = line.previousSibling;
                const last = line.nextSibling;
                if (first) {
                    line.append(...first.childNodes);
                    first.remove();
                }
                cursor.selectNodeContents(line);
                cursor.collapse(false);
                if (last) {
                    line.append(...last.childNodes);
                    last.remove();
                }
            }
            line.querySelectorAll("br").forEach((br) => br.remove());

            const newLines = text.split("\n");
            const lastText = newLines.pop();
            if (newLines.length) {
                // the text before the cursor moves to the first of the new lines
                const before = document.createRange();
                before.setStart(line, 0);
                before.setEnd(cursor.startContainer, cursor.startOffset);
                const head = before.extractContents();
                // a highlight around the cursor was split, the copy needs its annotation, too
                head.querySelectorAll(".r6o-annotation").forEach((span) => {
                    if (!span.annotation) {
                        span.annotation = line.querySelector(
                            `.r6o-annotation[data-id="${span.dataset.id}"]`
                        )?.annotation;
                    }
                });
                newLines.forEach((newText, i) => {
                    const div = document.createElement("div");
                    if (i === 0) div.append(head);
                    div.append(newText);
                    line.before(div);
                });
            }
            let { startContainer: node, startOffset: offset } = cursor;
            if (node.nodeType !== Node.TEXT_NODE) {
                node = document.createTextNode("");
                offset = 0;
                cursor.insertNode(node);
            }
            node.insertData(offset, lastText);
            sel.collapse(node, offset + lastText.length);
        },

        handleCopy(event) {
            event.preventDefault();
            const selection = window.getSelection();
            if (selection.rangeCount === 0) return;
            const range = selection.getRangeAt(0);
            const fragment = range.cloneContents();
            let copiedText = "";
            fragment.childNodes.forEach((node, index, array) => {
                if (
                    node.nodeType === Node.ELEMENT_NODE &&
                    node.tagName === "DIV" &&
                    node.hasAttribute("data-line-pk") &&
                    node.innerText.trim() === ""
                ) {
                    copiedText += "\n";
                } else {
                    copiedText += node.textContent + (index === array.length - 1 ? "" : "\n");
                }
            });
            event.clipboardData.setData("text/plain", copiedText);
        },

        showOverlay(ev) {
            let target = ev.target.closest("div");
            let index = Array.prototype.indexOf.call(target.parentNode.children, target);
            if (index > -1 && index < this.$refs.diploLineComponents.length) {
                let diploLine = this.$refs.diploLineComponents.find((dl)=>dl.line.order==index);
                if (diploLine) diploLine.showOverlay();
            } else {
                this.hideOverlay();
            }
        },

        hideOverlay() {
            if (this.$refs.diploLineComponents.length) {
                this.$refs.diploLineComponents[0].hideOverlay();
            }
        },

        async bulkUpdate() {
            if (!this.updatedLines.length) return false;
            const saved = await this.$store.dispatch("transcriptions/bulkUpdate", {
                lines: this.updatedLines,
                // the positions of the highlighted annotations are saved by this panel,
                // the server moves all others
                keepAnnotations: this.isRegionsModeEnabled ? [] : [...this.shownAnnotations],
            });
            this.updatedLines = [];
            return saved;
        },

        async bulkCreate() {
            if(this.createdLines.length) {
                await this.$store.dispatch("transcriptions/bulkCreate", this.createdLines);
                this.createdLines = [];
            }
        },

        addToList() {
            /*
               parse all lines if the content changed, add it to updated lines
             */
            this.$refs.diploLineComponents.forEach((currentLine) => {
                let content = currentLine.getEl().textContent;
                if(currentLine.line.currentTrans.content != content){
                    currentLine.line.currentTrans.content = content;
                    if(currentLine.line.currentTrans.pk) {
                        this.addToUpdatedLines(currentLine.line.currentTrans);
                    } else {
                        // NOTE: possibly never reached?
                        this.createdLines.push(currentLine.line.currentTrans);
                    }
                }
            });
        },

        addToUpdatedLines(lt) {
            /*
               if line already exists in updatedLines update its content on the list
             */
            let elt = this.updatedLines.find((l) => l.pk === lt.pk);
            if(elt == undefined) {
                this.updatedLines.push(lt);
            } else {
                elt.content = lt.content;
                elt.version_updated_at = lt.version_updated_at;
            }
        },

        setHeight() {
            const minHeight = Math.round(this.$store.state.parts.image.size[1] * this.ratio);
            this.$refs.contentContainer.style.minHeight =  `${minHeight}px`;
        },

        updateView() {
            if (this.legacyModeEnabled) {
                this.setHeight();
            }
        },

        setThisAnnoTaxonomy(taxo) {
            this.setTextAnnoTaxonomy(taxo);
        },

        /**
         * New UI: pressing an ontology's chip with text selected keeps that
         * selection (the press would drop it) for the click to annotate.
         */
        keepTextSelection(event) {
            this.pendingTextRange = null;
            const selection = document.getSelection();
            const container = this.$refs.contentContainer;
            if (!selection || selection.isCollapsed || !selection.rangeCount || !container) return;
            const range = selection.getRangeAt(0);
            if (!container.contains(range.commonAncestorContainer)) return;
            this.pendingTextRange = range.cloneRange();
            event.preventDefault();
        },

        /**
         * New UI chip click: with text selected, annotate it with this
         * ontology straight away (its editor opens on the selection); without,
         * switch the ontology on or off.
         */
        onTaxonomyClick(taxo) {
            const range = this.pendingTextRange;
            this.pendingTextRange = null;
            if (!range) {
                this.toggleTaxonomy(taxo);
                return;
            }
            if (this.currentTaxonomy != taxo) this.toggleTaxonomy(taxo);
            // once Recogito has taken the ontology's editor, the selection is
            // handed to it the way a mouse selection is (on mouseup)
            setTimeout(() => {
                const container = this.$refs.contentContainer;
                if (!container || this.currentTaxonomy != taxo) return;
                const selection = document.getSelection();
                selection.removeAllRanges();
                selection.addRange(range);
                // paper.js replaces window.MouseEvent: build a native one
                const mouseUp = document.createEvent("MouseEvent");
                mouseUp.initMouseEvent(
                    "mouseup", true, true, window, 1, 0, 0, 0, 0,
                    false, false, false, false, 0, null,
                );
                container.dispatchEvent(mouseUp);
            }, 0);
        },

        setTextAnnoTaxonomy(taxo) {
            var colorFormatter = function() {
                // todo: find a way to pass the marker_detail..
                return "colored-text";
            };
            var boldFormatter = function() {
                return "strong";
            };
            var italicFormatter = function() {
                return "italic";
            };
            let marker_map = {
                "Background Color": null,
                "Text Color": colorFormatter,
                "Bold" : boldFormatter,
                "Italic": italicFormatter
            };
            this.anno.formatter = marker_map[taxo.marker_type];
            this.setAnnoTaxonomy(taxo);
        },

        activateVK(div) {
            div.contentEditable = "true";
            this.$refs.diplomaticLines.contentEditable = "false";
            withVirtualKeyboard(div, () => {
                if (!this.isVKEnabled) return false;
                if (div.vkOnfocus) {
                    div.onfocus = div.vkOnfocus;
                } else {
                    window.enableVirtualKeyboard(div);
                    div.vkOnfocus = div.onfocus;
                }
                return true;
            });
            // new UI: the keyboard spans the panel's text
            if (!this.legacyModeEnabled) fitKeyboardOnFocus(div, this.$refs.diplomaticLines);
        },

        deactivateVK(div) {
            div.removeAttribute("contentEditable");
            this.$refs.diplomaticLines.contentEditable = "true";
            div.onfocus = (e) => { e.preventDefault() };
        },

        toggleVK() {
            this.isVKEnabled = !this.isVKEnabled;
            let vks = this.enabledVKs;
            if (this.isVKEnabled) {
                vks.push(this.documentId);
                this.$store.commit("document/setEnabledVKs", vks);
                window.userProfile.set("VK-enabled", vks);
            } else {
                // Make sure we save changes made before we remove the VK
                vks.splice(vks.indexOf(this.documentId), 1);
                this.$store.commit("document/setEnabledVKs", vks);
                window.userProfile.set("VK-enabled", vks);
            }
            this.applyVK();
        },

        applyVK() {
            if (this.isVKEnabled) {
                this.$refs.diplomaticLines.childNodes.forEach((c) => {
                    this.activateVK(c);
                });
                if (!this.legacyModeEnabled && this.isSortModeEnabled) {
                    this.$refs.diplomaticLines.contentEditable = "true";
                    this.sortable.option("disabled", true);
                    this.isSortModeEnabled = false;
                }
            } else {
                this.$refs.diplomaticLines.childNodes.forEach((c) => {
                    this.deactivateVK(c);
                });
            }
        },
        /**
         * New UI: Turn regions mode on and off.
         */
        toggleRegions() {
            this.isRegionsModeEnabled = !this.isRegionsModeEnabled;
        },
        /**
         * New UI: Handle multiselect of lines in regions mode.
         */
        handleSelectLine(evt, linePk) {
            if (evt.shiftKey && this.selectionAnchor) {
                // shift + click = select contiguous
                const originOrder = this.allLines.find(
                    (l) => l.pk === this.selectionAnchor
                ).order;
                const destOrder = this.allLines.find((l) => l.pk === linePk).order;
                if (originOrder > destOrder) {
                    this.selectedLines = this.allLines.filter(
                        (l) => l.order >= destOrder && l.order <= originOrder
                    ).map((l) => l.pk);
                } else {
                    this.selectedLines = this.allLines.filter(
                        (l) => l.order <= destOrder && l.order >= originOrder
                    ).map((l) => l.pk);
                }
            } else if (evt.metaKey) {
                // ctrl/cmd + click = add to selection or deselect
                if (this.selectedLines.includes(linePk)) {
                    this.selectedLines.splice(this.selectedLines.indexOf(linePk), 1);
                    this.selectionAnchor = null;
                } else {
                    this.selectedLines.push(linePk);
                    this.selectionAnchor = linePk;
                }
            } else {
                // click = new selection with just the one line
                this.selectedLines = [linePk];
                this.selectionAnchor = linePk;
            }
        },
        /**
         * New UI: ensure max height of DiploPanel takes height of annotation toolbar
         * into account.
         */
        recalculatePanelHeight() {
            let newHeight = "100vh - var(--editor-top) - 54px";
            if (this.$refs.annotationToolbar) {
                const toolbarHeight = this.$refs.annotationToolbar.clientHeight;
                newHeight = `100vh - var(--editor-top) - 54px - ${toolbarHeight}px`;
            }
            this.$refs.contentContainer.style.setProperty("min-height", `calc(${newHeight})`);
            this.$refs.contentContainer.style.setProperty("max-height", `calc(${newHeight})`);
        },
        /**
         * New UI: On region drag, set the dragged region's lines selected and set dragging state
         * on the store.
         */
        handleRegionDragStart(e, region) {
            this.selectedLines = region.lines.map((l) => l.pk);
            e.dataTransfer.setData("draggingPk", this.selectedLines[0]);
            setTimeout(() => {
                this.setIsDragging(true);
            }, 100);
        },
        /**
         * New UI: On drag end, turn off dragging state on the store.
         */
        handleRegionDragEnd() {
            setTimeout(() => {
                this.setIsDragging(false);
            }, 100);
        },
    }
}
</script>
