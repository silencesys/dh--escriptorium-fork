<template>
    <li
        class="escr-card-container escr-image-select-card"
        :class="{ 'escr-image-select-row': list }"
    >
        <div
            :class="{
                'escr-image-card': true,
                'image-selected': selected,
            }"
            dir="ltr"
            @click="$emit('toggle', page)"
        >
            <div class="img">
                <img
                    :src="page.thumbnail"
                    :alt="page.title || 'Page Thumbnail'"
                >
            </div>

            <label
                :for="`select-${page.pk}`"
                class="image-checkbox"
                @click.prevent.stop="$emit('toggle', page)"
            >
                <input
                    :id="`select-${page.pk}`"
                    type="checkbox"
                    class="sr-only"
                    :checked="selected"
                    :aria-label="`Select ${pageLabel}`"
                    readonly
                >
                <component
                    :is="selected ? 'CheckSquareFilledIcon' : 'CheckSquareIcon'"
                    v-if="list"
                    aria-hidden="true"
                />
                <template v-else>
                    <CheckCircleFilledIcon aria-hidden="true" />
                    <span aria-hidden="true" />
                </template>
            </label>

            <span class="element-number">{{ page.order + 1 }}</span>

            <!-- a row has room for the full names -->
            <div
                v-if="list"
                class="filename"
            >
                {{ pageLabel }}
                <span
                    v-if="page.filename && page.filename !== pageLabel"
                    class="original-filename"
                >{{ page.filename }}</span>
            </div>
            <!-- filename with tooltip for overflow -->
            <VDropdown
                v-else
                placement="bottom"
                :triggers="['hover']"
                theme="escr-tooltip-small"
                class="filename"
            >
                <span>{{ pageLabel }}</span>
                <template #popper>
                    {{ pageLabel }}
                </template>
            </VDropdown>

            <div
                v-if="availableTranscriptions && availableTranscriptions.length"
                class="escr-card-transcription-select"
                @click.stop
            >
                <select
                    :value="
                        currentTranscriptionId || currentDefaultTranscriptionId
                    "
                    :disabled="!selected"
                    @change="
                        (e) =>
                            $emit('update-transcription', page, e.target.value)
                    "
                >
                    <option
                        v-for="t in availableTranscriptions"
                        :key="t.id || t.pk"
                        :value="t.id || t.pk"
                    >
                        {{ t.name }}
                    </option>
                </select>
            </div>
        </div>
    </li>
</template>

<script>
import { mapState } from "vuex";
import { Dropdown as VDropdown } from "floating-vue";
import CheckCircleFilledIcon from "../Icons/CheckCircleFilledIcon/CheckCircleFilledIcon.vue";
import CheckSquareFilledIcon from "../Icons/CheckSquareFilledIcon/CheckSquareFilledIcon.vue";
import CheckSquareIcon from "../Icons/CheckSquareIcon/CheckSquareIcon.vue";
import "../ImageCard/ImageCard.css";
import "./ImageSelectCard.css";

export default {
    name: "ImageSelectCard",
    components: {
        CheckCircleFilledIcon,
        CheckSquareFilledIcon,
        CheckSquareIcon,
        VDropdown
    },
    props: {
        page: { type: Object, required: true },
        selected: { type: Boolean, default: false },
        availableTranscriptions: { type: Array, default: () => [] },
        defaultTranscriptionId: { type: [Number, String], default: null },
        list: { type: Boolean, default: false },
    },
    computed: {
        ...mapState("collection", {
            collectionItems: (state) => state.currentCollection.items,
        }),
        pageLabel() {
            const { name, filename, title, pk } = this.page;
            return name || filename || title || `Page ${pk}`;
        },
        /**
         * look up this part's currently selected transcription in the collection store
         */
        currentTranscriptionId() {
            const collectionItem = this.collectionItems.find(
                (item) => item.document_part === this.page.pk,
            );
            return collectionItem ? collectionItem.transcription_layer : null;
        },
        /**
         * choose manual by default
         */
        currentDefaultTranscriptionId() {
            if (this.defaultTranscriptionId) {
                return this.defaultTranscriptionId;
            }
            const avail = this.availableTranscriptions;
            if (!avail?.length) {
                return "";
            }
            const manual = avail.find((t) => t.name === "manual");
            return manual ? manual.id || manual.pk : avail[0].id || avail[0].pk;
        },
    },
};
</script>
