<template>
    <div
        v-if="data.models && data.models.length"
        class="escr-models-panel"
    >
        <details
            v-for="model in data.models"
            :key="model.pk"
            class="escr-model-details"
        >
            <summary :title="model.name">
                <ChevronRightIcon class="escr-model-chevron" />
                <span class="escr-model-name">{{ model.name }}</span>
                <a
                    v-if="model.file"
                    :href="model.file"
                    class="escr-model-download"
                    aria-label="Download model file"
                    title="Download model file"
                >
                    <DownloadIcon />
                </a>
            </summary>
            <dl>
                <dt>Role</dt>
                <dd>{{ model.job }}</dd>
                <dt>Script</dt>
                <dd>{{ model.script || "-" }}</dd>
                <dt>Size</dt>
                <dd>{{ filesize(model.file_size) }}</dd>
                <dt>Trained from</dt>
                <dd>{{ model.parent || "-" }}</dd>
                <dt>Status</dt>
                <dd>
                    <span
                        class="escr-state"
                        :class="isTrained(model) ? 'escr-state--finished' : 'escr-state--canceled'"
                    >
                        <component :is="isTrained(model) ? 'CheckIcon' : 'XIcon'" />
                        {{ isTrained(model) ? "Trained" : "Not yet" }}
                    </span>
                </dd>
                <dt>Accuracy</dt>
                <dd>
                    {{ model.accuracy_percent ? `${model.accuracy_percent.toFixed(2)}%` : "-" }}
                </dd>
                <dt>Rights</dt>
                <dd>{{ model.rights }}</dd>
                <dt>Sharing</dt>
                <dd v-if="model.can_share">
                    <a :href="`/model/${model.pk}/#sharing`">Share</a>
                </dd>
                <dd v-else>
                    -
                </dd>
            </dl>
        </details>
    </div>
    <EscrLoader
        v-else
        :loading="data.loading"
        no-data-message="No models to display."
    />
</template>
<script>
import {
    CheckIcon, ChevronRightIcon, DownloadIcon, XIcon,
} from "../Icons/Lucide/icons";
import EscrLoader from "../Loader/Loader.vue";
import { filesizeformat } from "../../store/util/filesize";
import "./ModelsPanel.css";

export default {
    name: "EscrModelsPanel",
    components: {
        CheckIcon, ChevronRightIcon, DownloadIcon, EscrLoader, XIcon,
    },
    props: {
        data: {
            type: Object,
            required: true,
        },
    },
    methods: {
        /**
         * Whether the model is trained: not training, and has a file.
         */
        isTrained(model) {
            return !model.training && !!model.file;
        },
        /**
         * Format the filesize similarly to how Django formats it.
         */
        filesize(bytes) {
            return filesizeformat(bytes);
        },
    }
}
</script>
