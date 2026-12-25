import Vue from "vue";
import { gettextReady } from "../../src/translations";

// on #vue-global-nav: the page's own bundle draws the navigation
export const DRAWN_BY_PAGE = "data-drawn-by-page";

/**
 * Mounts a page that draws the global navigation itself, once $gettext exists.
 * That can be after the standalone navigation decides whether to mount
 * (globalNavigation.js), so it is told right away.
 */
export default function mountPage(options) {
    document.getElementById("vue-global-nav")?.setAttribute(DRAWN_BY_PAGE, "");
    return gettextReady.then(() => new Vue(options));
}
