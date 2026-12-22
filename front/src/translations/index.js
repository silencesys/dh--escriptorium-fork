// Translations of the Vue components with vue-gettext: `v-translate` in
// templates, `$gettext("...")` elsewhere. The English texts are the msgids.
//
// `npm run gettext:extract` updates template.pot and the catalogs (*.po),
// `npm run gettext:compile` (part of each build) makes the JSON files below.
import Vue from "vue";
import Gettext from "vue-gettext";

// one chunk per language, only loaded when the language is used
const catalogs = {
    de: () => import(/* webpackChunkName: "locale-de" */ "./de.json"),
    fr: () => import(/* webpackChunkName: "locale-fr" */ "./fr.json"),
};

async function install() {
    // Django selects the language, see base.html
    const language = document.documentElement.lang;
    let translations = {};
    if (language in catalogs) {
        try {
            translations = (await catalogs[language]()).default;
        } catch (error) {
            // show the page in English rather than not at all
            console.error(error);
        }
    }
    Vue.use(Gettext, { translations, silent: true });
    Vue.config.language = language;
}

/** Resolves when components can be mounted: $gettext doesn't exist before. */
export const gettextReady = install();
