// the catalogs are made by `npm run gettext:compile`
jest.mock("../../src/translations", () => ({ gettextReady: Promise.resolve() }));

import mountPage, { DRAWN_BY_PAGE } from "../../vue/exports/mountPage";

describe("mountPage", () => {
    beforeEach(() => {
        document.body.innerHTML = "<div id=\"vue-global-nav\"></div><div id=\"page\"></div>";
    });

    const page = { el: "#page", render: (h) => h("main", "mounted") };

    it("claims the navigation before the translations are ready", async () => {
        const mounted = mountPage(page);
        // the standalone navigation decides now, the page is not there yet
        expect(document.getElementById("vue-global-nav").hasAttribute(DRAWN_BY_PAGE)).toBe(true);
        expect(document.querySelector("main")).toBeNull();
        await mounted;
        expect(document.querySelector("main").textContent).toBe("mounted");
    });

    it("mounts on a page without the standalone navigation", async () => {
        document.getElementById("vue-global-nav").remove();
        await mountPage(page);
        expect(document.querySelector("main")).not.toBeNull();
    });
});
