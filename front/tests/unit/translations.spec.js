// the catalogs are made by `npm run gettext:compile`
jest.mock("../../src/translations/de.json", () => ({ de: { Projects: "Projekte" } }), {
    virtual: true,
});

describe("translations", () => {
    const Component = {
        render(h) {
            return h("p", [
                h("span", { directives: [{ name: "translate" }] }, "Projects"),
                " " + this.$gettext("Models"),
            ]);
        },
    };
    const render = async (language) => {
        document.documentElement.lang = language;
        // a new Vue each time: a plugin can't be installed twice
        jest.resetModules();
        const Vue = require("vue");
        await require("../../src/translations").gettextReady;
        return new Vue(Component).$mount().$el.textContent;
    };

    it("uses the catalog of the language which Django has selected", async () => {
        // a text without translation stays in English
        expect(await render("de")).toBe("Projekte Models");
    });

    it("shows the English texts for a language without catalog", async () => {
        expect(await render("en")).toBe("Projects Models");
    });
});
