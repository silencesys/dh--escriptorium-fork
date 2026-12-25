import { assign } from "lodash";
import * as api from "../api";

export const initialState = () => ({
    all: [],
});

export const mutations = {
    set(state, annotations) {
        state.all = annotations.map((r) => ({ ...r, loaded: true }));
    },
    append(state, annotation) {
        state.all.push({ ...annotation, loaded: false });
    },
    load(state, pk) {
        let index = state.all.findIndex((l) => l.pk == pk);
        state.all[index].loaded = true;
    },
    /* update (state, { pk, annotation }) {
     *     let index = state.all.findIndex(a=>a.pk==pk)
     *     if (index < 0) return
     * }, */
    remove(state, pk) {
        let index = state.all.findIndex((a) => a.pk == pk);
        if (index < 0) return;
        Vue.delete(state.all, index);
    },
    reset(state) {
        assign(state, initialState());
    },
};

export const actions = {
    async fetch({ commit, rootState }) {
        commit("reset");
        const part = rootState.parts.pk;
        const transcription = rootState.transcriptions.selectedTranscription;
        let next = true,
            page = 1;
        let data = [];
        while (next) {
            let resp = await api.retrieveTextAnnotations(
                rootState.document.id,
                part,
                transcription,
                page,
            );
            page = page + 1;
            data.push(...resp.data.results);
            next = resp.data.next;
        }
        // the page or the transcription layer was changed in the meantime
        if (
            part !== rootState.parts.pk ||
            transcription !== rootState.transcriptions.selectedTranscription
        )
            return [];
        commit("set", data);
        return data;
    },

    async create({ commit, rootState }, annotation) {
        const resp = await api.createTextAnnotation(
            rootState.document.id,
            rootState.parts.pk,
            annotation,
        );
        let newAnnotation = resp.data;

        commit("append", newAnnotation);

        return newAnnotation;
    },

    async update({ rootState }, annotation) {
        const resp = await api.updateTextAnnotation(
            rootState.document.id,
            annotation.part, // the page may have changed since the edit
            annotation.id,
            annotation,
        );

        return resp.data;
    },

    async delete({ commit, rootState }, annotationPk) {
        try {
            await api.deleteTextAnnotation(
                rootState.document.id,
                rootState.parts.pk,
                annotationPk,
            );
        } catch (err) {
            // already deleted with its text, which was changed in the line dialog
            if (err.response?.status !== 404) throw err;
        }
        commit("remove", annotationPk);
    },
};

export default {
    namespaced: true,
    state: initialState(),
    mutations,
    actions,
};
