import Vue from "vue/dist/vue";
import TestUtilsVue from "vue";
import Vuex from "vuex";
import Gettext from "vue-gettext";

// Vue is used as a global in many components (Vue.extend, Vue.nextTick, etc.)
global.Vue = Vue;
Vue.use(Vuex);
// $gettext and v-translate, without catalogs: they return the English texts.
// The Vue of @vue/test-utils is not the one above.
[Vue, TestUtilsVue].forEach((v) => v.use(Gettext, { translations: {}, silent: true }));
