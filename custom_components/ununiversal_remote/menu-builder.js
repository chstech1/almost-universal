/* The editable draft shares the fixed-profile handheld preview shell. */

const behaviorOf = control => control.action ? "action" : Object.hasOwn(control, "link") ? "link" : control.back ? "back" : "";
const roleOf = page => page.dpad ?? (page.mode === "device" ? "device" : "none");
const frame = id => ({ id, focus: null, result: "" });
const presentations = { climate: "Climate", fan: "Fan", tv: "TV / Video", music: "Music" };
const climateShortcuts = { up: "heat_up", down: "heat_down", left: "cool_down", right: "cool_up" };
const defaultTheme = "almost-universal";
const themeLabels = { panel: "Panel", surface: "Surface", text: "Text", muted: "Muted",
  focus: "Focus", on_focus: "On focus", line: "Line", alert: "Alert" };

function applyPalette(node, colors) {
  for (const [role, color] of Object.entries(colors)) {
    node.style.setProperty(`--lcd-${role.replace("_", "-")}`, color);
  }
}

function setIcon(record, id) {
  if (id) record.icon = id;
  else delete record.icon;
}

function upgradePage(page) {
  const { mode, ...values } = page;
  return { ...values, dpad: roleOf(page), layout: "tiles", items: [], next_item_id: 1,
    controls: { back: { back: true }, ...page.controls } };
}

export class MenuBuilder {
  constructor(host, call, states, { draft, revision, schema, handheld }) {
    this.host = host;
    this.call = call;
    this.states = states;
    this.schema = schema;
    this.icons = new Map((schema.icons ?? []).map(icon => [icon.id, icon]));
    this.revision = revision;
    this.handheld = handheld;
    this.handheldRequest = 0;
    this.dirty = this.busy = false;
    this.template = "blank";
    this.entities = {};
    this.workspace = null;
    this.testToken = null;
    this.pressId = 0;
    this.request = 0;
    this.epoch = 0;
    this.install(draft);
  }

  get page() { return this.draft.pages[this.selected]; }
  get themes() { return { ...this.schema.builtin_themes, ...this.draft.themes }; }
  get stack() { return this.workspace === "preview" ? this.testStack : this.designerStack; }
  get view() { return this.stack.at(-1); }
  get previewId() { return this.view.id; }
  get previewPage() { return this.draft.pages[this.previewId]; }
  get result() { return this.view.result; }
  set result(value) { this.view.result = value; }

  install(draft) {
    this.draft = structuredClone(draft);
    this.selected = draft.entry;
    this.designerStack = [frame(draft.entry)];
    this.testStack = [frame(draft.entry)];
    this.key = this.schema.soft_keys[0];
    this.item = null;
    this.route = null;
    this.routeNotice = "";
    this.libraryTheme = defaultTheme;
    this.epoch++;
  }

  mount() {
    const h = this.host;
    h.$(".draft-layout").classList.add("builder-workspace");
    h.$("h1").textContent = "Menu builder";
    h.$("#profile-detail").setAttribute("role", "status");
    this.showHandheldStatus(this.revision, this.handheld);
    h.$(".builder-toolbar").hidden = false;
    h.$("header").append(h.$("#save-status"));
    h.$("#download").hidden = true;
    h.$("#online").closest("label").hidden = true;
    h.$("#reset").hidden = true;
    h.$("#jump-to-preview").onclick = () => h.$(".handset").focus();
    h.$("#jump-to-editor").onclick = () => h.$("#builder-page").focus();
    h.$("#designer-reset").onclick = () => this.navigate(this.selected, true);
    for (const button of h.shadowRoot.querySelectorAll("[data-workspace]")) {
      button.onclick = () => this.showWorkspace(button.dataset.workspace);
    }
    h.$("#draft-save").onclick = () => this.save();
    h.$("#draft-reload").onclick = () => this.reload();
    h.$("#draft-export").onclick = () => this.export();
    h.$("#draft-import").onclick = () => h.$("#draft-file").click();
    h.$("#draft-file").onchange = event => {
      const file = event.target.files[0];
      event.target.value = "";
      if (file) this.import(file);
    };
    this.showWorkspace("page");
    h.$(".builder-nav").hidden = false;
    this.showSavedStatus();
  }

  showWorkspace(workspace) {
    if (this.workspace === workspace || this.busy) return;
    this.disarm();
    this.workspace = workspace;
    this.epoch++;
    const h = this.host;
    for (const button of h.shadowRoot.querySelectorAll("[data-workspace]")) {
      button.setAttribute("aria-pressed", String(button.dataset.workspace === workspace));
    }
    h.$(".draft-layout").classList.toggle("builder-flow", workspace === "flow");
    h.$(".draft-layout").classList.toggle("builder-designer", workspace === "page");
    h.$(".preview").hidden = workspace === "flow";
    h.$("#preview").textContent = workspace === "page" ? "Page preview" : "Remote preview";
    for (const selector of ["#jump-to-preview", "#jump-to-editor", "#designer-reset"]) {
      h.$(selector).hidden = workspace !== "page";
    }
    h.$("#fields").classList.toggle("designer-fields", workspace === "page");
    h.$("#editor").textContent = { preview: "Test controls", page: "Page Designer", flow: "Flow Design" }[workspace];
    this.draw();
  }

  showHandheldStatus(revision, handheld) {
    this.handheldRequest++;
    this.handheld = handheld;
    const detail = this.host.$("#profile-detail");
    if (!handheld) {
      detail.textContent = "Draft editing and offline export";
      return;
    }
    if (this.offline) {
      detail.textContent = "Handheld status unavailable while Home Assistant is offline";
      return;
    }
    const connection = handheld.connected ? "Handheld connected"
      : handheld.paired_address ? "Handheld disconnected" : "No paired handset";
    const saved = revision ? `Saved revision ${revision}` : "No saved revision";
    const acknowledged = handheld.acknowledged_revision == null ? "Handheld upload unavailable"
      : `Acknowledged revision ${handheld.acknowledged_revision}`;
    const dispatch = handheld.dispatch_ready ? "Authored actions ready"
      : !handheld.dispatch_enabled ? "Authored draft dispatch inactive"
      : handheld.connected ? "Dispatch waiting for pin validation" : "Dispatch waiting for connection";
    detail.textContent = `Last check · ${connection} · ${saved} · ${acknowledged} · ${dispatch}`;
  }

  async refreshHandheldStatus() {
    if (!this.handheld || this.offline) return;
    const request = ++this.handheldRequest;
    const detail = this.host.$("#profile-detail");
    detail.textContent = "Checking handheld status…";
    try {
      const { revision, handheld } = await this.call("draft_get");
      if (request === this.handheldRequest) this.showHandheldStatus(revision, handheld);
    } catch {
      if (request === this.handheldRequest) detail.textContent = "Handheld status unavailable";
    }
  }

  showSavedStatus() {
    this.notice(this.revision ? `Saved in Home Assistant · Revision ${this.revision}` : "Starter draft");
  }

  notice(message, error = false) {
    const status = this.host.$("#save-status");
    status.textContent = message;
    status.classList.toggle("builder-error", error);
    this.host.$("#draft-save").disabled = this.busy || !this.dirty;
  }

  async withDraft(status, work) {
    if (this.busy) return;
    this.busy = true;
    this.disarm();
    const h = this.host;
    h.$("#fields").inert = true;
    for (const id of ["draft-save", "draft-reload", "draft-import", "draft-export"]) h.$(`#${id}`).disabled = true;
    this.notice(status);
    try {
      await work();
    } catch (error) {
      this.notice(error.message || "Home Assistant could not open the draft.", true);
    } finally {
      this.busy = false;
      h.$("#fields").inert = false;
      for (const id of ["draft-reload", "draft-import", "draft-export"]) h.$(`#${id}`).disabled = false;
      h.$("#draft-save").disabled = !this.dirty;
    }
  }

  async save() {
    await this.withDraft("Saving draft…", async () => {
      const { draft, revision } = await this.call("draft_save", { draft: this.draft, revision: this.revision });
      this.draft = draft;
      this.revision = revision;
      this.dirty = false;
      this.epoch++;
      this.draw();
      this.showSavedStatus();
      this.refreshHandheldStatus();
    });
  }

  async reload() {
    if (this.dirty && !window.confirm("Discard unsaved edits and reload the saved draft?")) return;
    await this.withDraft("Loading draft…", async () => {
      const { draft, revision, handheld } = await this.call("draft_get");
      this.revision = revision;
      this.showHandheldStatus(revision, handheld);
      this.dirty = false;
      this.install(draft);
      this.draw();
      this.showSavedStatus();
    });
  }

  async import(file) {
    await this.withDraft("Validating menu file…", async () => {
      if (file.size > this.schema.max_draft) throw new Error("Choose a menu file smaller than 32 KiB.");
      let parsed;
      try {
        parsed = JSON.parse(await file.text());
      } catch {
        throw new Error("The file is not valid JSON.");
      }
      const { draft } = await this.call("draft_validate", { draft: parsed });
      if (this.dirty && !window.confirm("Replace the unsaved editor draft with this file?")) {
        this.notice("Unsaved draft");
        return;
      }
      this.install(draft);
      this.draw();
      this.changed("Imported draft · Save to keep it in Home Assistant");
    });
  }

  async export() {
    await this.withDraft("Validating draft…", async () => {
      const { draft } = await this.call("draft_validate", { draft: this.draft });
      this.download("almost-universal-menu.json", JSON.stringify(draft));
      this.notice(this.dirty ? "Downloaded draft · Unsaved edits" : "Downloaded draft");
    });
  }

  download(name, data) {
    const url = URL.createObjectURL(new Blob([data], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  changed(message = "Unsaved draft") {
    this.dirty = true;
    this.epoch++;
    if (this.workspace === "page" && this.previewId !== this.selected) this.designerStack = [frame(this.selected)];
    this.result = "";
    this.notice(message);
    if (this.workspace !== "flow") this.host.renderPreview();
  }

  themeChanged() {
    this.upgrade(4);
    this.dirty = true;
    this.notice("Unsaved draft");
    this.host.renderPreview();
  }

  async addPage() {
    const id = this.nextPageId();
    if (Object.keys(this.draft.pages).length >= this.schema.max_pages || id > 255) return;
    await this.withDraft("Creating page…", async () => {
      const page = await this.getTemplate();
      if (page.presentation) this.upgrade(3);
      this.draft.next_page_id = id + 1;
      this.draft.pages[id] = page.mode && this.draft.version > 1 ? upgradePage(page) : page;
      this.template = "blank";
      this.entities = {};
      this.selectPage(id);
      this.changed();
      this.draw();
    });
    if (!this.draft.pages[id]) return;
    this.showWorkspace("page");
    this.host.$("#builder-title")?.focus();
  }

  getTemplate() {
    return this.call("draft_template", { template: this.template, entities: this.entities, interactive: true });
  }

  async addTemplateToPage() {
    await this.withDraft("Adding template controls…", async () => {
      const template = await this.getTemplate();
      const page = this.page;
      let enableCursor = false;
      if (template.presentation === "climate") {
        const target = this.entities.climate;
        const controls = [...Object.values(page.controls), ...(page.items ?? [])];
        if (controls.some(({ action }) => /^(heat|cool)_(up|down)$/.test(action?.kind) && action.target !== target)) {
          throw new Error("This page already uses a different thermostat. Choose that thermostat or create a separate Climate page.");
        }
        const assignedPad = this.schema.dpad_keys.filter(key => behaviorOf(page.controls[key] ?? {}));
        enableCursor = !page.presentation && !page.items?.length && roleOf(page) === "device" && assignedPad.length > 0
          && assignedPad.every(key => climateShortcuts[key] && page.controls[key].action?.kind === climateShortcuts[key]
            && page.controls[key].action.target === target);
      }
      this.upgrade(3);
      page.presentation ??= template.presentation;
      page.icon ??= template.icon;
      for (const [key, control] of Object.entries(template.controls)) page.controls[key] ??= control;
      let skipped = 0;
      for (const item of template.items) {
        if (page.items.some(existing => existing.action?.kind === item.action.kind)) continue;
        if (page.items.length >= this.schema.max_items || page.next_item_id > 255) {
          skipped++;
          continue;
        }
        page.items.push({ ...item, id: page.next_item_id++ });
      }
      if (enableCursor && page.items.length) page.dpad = "cursor";
      const note = skipped ? " · Screen item limit reached"
        : enableCursor && page.items.length ? " · Screen cursor enabled. Device-key assignments kept."
          : page.items.length && roleOf(page) !== "cursor" ? " · Select Screen cursor to use the items" : "";
      this.changed(`Template added to the draft${note}`);
      this.draw("builder-merge-template");
    });
  }

  nextPageId() {
    let id = this.draft.next_page_id;
    const destinations = new Set(Object.values(this.draft.pages)
      .flatMap(page => [...Object.values(page.controls), ...(page.items ?? [])].map(control => control.link)));
    while (destinations.has(id)) id++;
    return id;
  }

  deletePage() {
    if (this.selected === this.draft.entry) return;
    delete this.draft.pages[this.selected];
    if (this.draft.flow_positions) delete this.draft.flow_positions[this.selected];
    // Retain links to the deleted stable ID so Flow Design can show and repair them.
    this.selectPage(this.draft.entry);
    if (this.testStack.some(view => !this.draft.pages[view.id])) this.testStack = [frame(this.selected)];
    this.draw("builder-page");
    this.changed();
  }

  pageOptions() {
    return Object.entries(this.draft.pages).map(([id, page]) => [id, page.title || "Untitled"]);
  }

  selectPage(id) {
    this.selected = id;
    this.designerStack = [frame(id)];
    this.key = this.schema.soft_keys[0];
    this.item = null;
    this.epoch++;
  }

  upgrade(version = 2) {
    if (this.draft.version === 1) {
      for (const page of Object.values(this.draft.pages)) {
        Object.assign(page, upgradePage(page));
        delete page.mode;
      }
    }
    this.draft.version = Math.max(this.draft.version, version);
  }

  icon(id) {
    const entry = this.icons.get(id);
    if (!entry) return null;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "menu-icon");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    for (const data of entry.paths) {
      const path = document.createElementNS(svg.namespaceURI, "path");
      path.setAttribute("d", data);
      svg.append(path);
    }
    return svg;
  }

  iconPicker(tools, id, label, selected, update) {
    const { el, button } = tools;
    const picker = el("details", undefined, { class: "icon-picker" });
    const summary = el("summary", undefined, { id, "aria-label": `${label} · ${this.icons.get(selected)?.label || selected || "None"}` });
    const icon = this.icon(selected);
    if (icon) summary.append(icon);
    summary.append(el("span", label), el("span", this.icons.get(selected)?.label ?? (selected ? "Unknown icon" : "None"), { class: "muted" }));
    const search = el("input", undefined, { type: "search", placeholder: "Search icons", "aria-label": `Search ${label.toLowerCase()} icons` });
    const results = el("div", undefined, { class: "icon-results" });
    const render = () => {
      const query = search.value.trim().toLowerCase();
      results.replaceChildren();
      const categories = new Map();
      for (const entry of this.icons.values()) {
        if (!`${entry.id} ${entry.label} ${entry.category}`.toLowerCase().includes(query)) continue;
        if (!categories.has(entry.category)) categories.set(entry.category, []);
        categories.get(entry.category).push(entry);
      }
      for (const [category, entries] of categories) {
        const group = el("fieldset", undefined, { class: "icon-category" });
        group.append(el("legend", category));
        const grid = el("div", undefined, { class: "icon-options" });
        for (const entry of entries) {
          const control = button("", () => apply(entry.id));
          control.title = entry.label;
          control.setAttribute("aria-label", entry.label);
          control.setAttribute("aria-pressed", String(entry.id === selected));
          control.append(this.icon(entry.id), el("span", entry.label));
          grid.append(control);
        }
        group.append(grid);
        results.append(group);
      }
      if (!categories.size) results.append(el("p", "No matching icons.", { class: "muted", role: "status" }));
    };
    const apply = value => {
      if (value) this.upgrade(3);
      update(value);
      this.changed();
      this.draw(id);
    };
    search.oninput = render;
    picker.ontoggle = () => { if (picker.open && !results.childElementCount) render(); };
    const clear = button("No icon", () => apply(null), !selected);
    picker.append(summary, search, clear, results);
    return picker;
  }

  draw(focus) {
    this.host.renderEditor();
    this.host.renderPreview();
    if (focus) this.host.$(`#${focus}`)?.focus();
  }

  renderThemeLibrary(tools, options) {
    const { el, field, select, button, editText } = tools;
    const theme = this.themes[this.libraryTheme];
    const custom = this.draft.themes?.[this.libraryTheme];
    const library = el("details", undefined, { id: "builder-themes", class: "theme-library" });
    library.open = this.host.$("#builder-themes")?.open ?? false;
    const sample = el("div", undefined, { class: "theme-sample", role: "group", "aria-label": "Palette sample" });
    sample.append(el("span", "Idle"), el("span", "Selected"), el("span", "Low battery"));
    applyPalette(sample, theme.colors);
    const menuDefault = select("builder-default-theme",
      [["", "Almost Universal (built-in default)"], ...options], this.draft.default_theme ?? "", id => {
        if (id) this.draft.default_theme = id;
        else delete this.draft.default_theme;
        this.themeChanged();
      });
    const picker = select("builder-library-theme", options, this.libraryTheme, id => {
      this.libraryTheme = id;
      this.draw("builder-library-theme");
    });
    const copy = button("Copy as custom theme", () => {
      const themes = this.draft.themes ??= {};
      let number = 1;
      while (Object.hasOwn(themes, `custom-${number}`)) number++;
      this.libraryTheme = `custom-${number}`;
      themes[this.libraryTheme] = { name: `Custom theme ${number}`, colors: { ...theme.colors } };
      this.themeChanged();
      this.draw("builder-theme-name");
    }, Object.keys(this.draft.themes ?? {}).length >= this.schema.max_custom_themes);
    library.append(el("summary", "Theme library"), field("Menu default theme", menuDefault),
      field("Browse themes", picker), sample, copy);
    if (custom) {
      const name = editText(custom.name, value => {
        custom.name = value;
        for (const control of [picker, menuDefault, this.host.$("#builder-page-theme")]) {
          [...control.options].find(option => option.value === this.libraryTheme).textContent = value || "Unnamed theme";
        }
        this.themeChanged();
      }, { id: "builder-theme-name", maxlength: "40" });
      const colors = el("div", undefined, { class: "theme-colors" });
      for (const role of this.schema.theme_roles) {
        const input = el("input", undefined, { type: "color", value: custom.colors[role] });
        input.oninput = () => {
          custom.colors[role] = input.value;
          applyPalette(sample, custom.colors);
          this.themeChanged();
        };
        colors.append(field(themeLabels[role], input));
      }
      library.append(field("Theme name", name), colors);
    }
    return library;
  }

  renderEditor(root, { el, field, choice, editText, buttons }) {
    const button = (label, fn, disabled = false) => {
      const control = el("button", label, { type: "button" });
      control.disabled = disabled;
      control.onclick = fn;
      return control;
    };
    const group = (label) => {
      const control = el("fieldset", undefined, { class: "tile-fields" });
      control.append(el("legend", label));
      return control;
    };
    const select = (id, options, value, update) => {
      const node = choice(options, String(value), update);
      node.id = id;
      return node;
    };
    const entity = (id, domains, target, update, spec = {}) => {
      const states = this.states();
      const allowed = Array.isArray(domains) ? domains : [domains];
      const options = Object.values(states)
        .filter(state => {
          const domain = state.entity_id.split(".")[0];
          const required = spec.domain_features?.[domain] ?? spec.feature;
          const attrs = state.attributes;
          if (!allowed.includes(domain) || (required && !(attrs.supported_features & required))) return false;
          return !spec.device_class || attrs.device_class === spec.device_class || (!attrs.device_class
            && (Object.hasOwn(attrs, spec.fallback_attribute) || (attrs.supported_features & spec.fallback_feature)));
        })
        .map(state => [state.entity_id, `${state.attributes.friendly_name || state.entity_id} · ${state.entity_id}`])
        .sort((a, b) => a[1].localeCompare(b[1]));
      if (target && !options.some(([id]) => id === target)) options.push([target, `${target} (Unavailable or unsupported)`]);
      return select(id, [["", spec.optional ? "None" : "Select an entity"], ...options], target, update);
    };
    const tools = { el, field, button, group, select, entity, buttons, editText };
    if (this.workspace === "preview") return this.renderTestControls(root, tools);
    if (this.workspace === "flow") return this.renderFlow(root, tools);

    const page = this.page;
    const isHome = this.selected === this.draft.entry;
    const pageGroup = group(isHome ? "Home page" : "Page");
    const pages = this.pageOptions();
    const picker = select("builder-page", pages, this.selected, id => {
      this.selectPage(Number(id));
      this.draw("builder-page");
    });
    const title = editText(page.title, value => {
      page.title = value;
      picker.selectedOptions[0].textContent = value || "Untitled";
      this.changed();
    }, { id: "builder-title", maxlength: "24" });
    const actions = el("div", undefined, { class: "builder-row" });
    actions.append(button("Open in Preview & Test", () => {
      this.testStack = [frame(this.selected)];
      this.showWorkspace("preview");
      this.host.$(".handset").focus();
    }), button("Templates", () => this.host.$("#builder-template").focus()),
    button("Delete page", () => this.deletePage(), isHome));
    pageGroup.append(field("Edit page", picker), field(isHome ? "Home display title" : "Page name", title),
      this.iconPicker(tools, "page-icon", "Page icon", page.icon, value => setIcon(page, value)));
    if (this.schema.builtin_themes) {
      const options = Object.entries(this.themes).map(([id, theme]) => [id, theme.name || "Unnamed theme"]);
      const pageTheme = select("builder-page-theme", [["", "Use default"], ...options], page.theme ?? "", id => {
        if (id) page.theme = id;
        else delete page.theme;
        this.themeChanged();
      });
      pageGroup.append(field("Page theme", pageTheme), this.renderThemeLibrary(tools, options));
    }
    if (page.presentation) {
      pageGroup.append(field("Template layout", select("builder-presentation",
        [["", "Standard"], ...Object.entries(presentations)], page.presentation, value => {
          if (value) page.presentation = value;
          else delete page.presentation;
          this.changed();
          this.draw("builder-title");
        })));
    }
    pageGroup.append(actions);

    const entryGroup = this.schema.entry_actions ? group("On entry") : null;
    if (entryGroup) {
      entryGroup.append(el("p", "Available in Draft Preview and Live Test.", { class: "muted" }));
      const kinds = this.schema.entry_actions.map(kind => [kind, this.schema.actions[kind].label]);
      entryGroup.append(field("Page entry action", select("builder-on-entry", [["", "None"], ...kinds],
        page.on_entry?.kind || "", kind => {
          if (kind) page.on_entry = { kind, target: "" };
          else delete page.on_entry;
          this.changed();
          this.draw("builder-on-entry");
        })));
      if (page.on_entry) {
        const { kind, target } = page.on_entry;
        entryGroup.append(field("Entry action entity", entity("builder-entry-target", this.schema.actions[kind].domain,
          target, value => {
            page.on_entry.target = value;
            this.changed();
          })));
      }
    }

    root.replaceChildren(pageGroup, this.renderItems(tools), this.renderKeys(tools),
      ...(entryGroup ? [entryGroup] : []), this.renderCreation(tools));
  }

  renderCreation({ el, field, button, group, select, entity }) {
    const create = group("Create page");
    const templates = this.schema.templates;
    const roles = templates[this.template].roles;
    create.append(field("How should the page start?", select("builder-template",
      Object.entries(templates).map(([id, option]) => [id, option.label]), this.template, template => {
        this.template = template;
        this.entities = {};
        this.draw("builder-template");
      })));
    const add = button("Create page", () => this.addPage());
    const merge = this.workspace === "page" && this.template !== "blank"
      ? button("Add template to edited page", () => this.addTemplateToPage()) : null;
    const updateAdd = () => {
      const missing = Object.entries(roles).some(([key, role]) => role.required && !this.entities[key]);
      add.disabled = this.pageOptions().length >= this.schema.max_pages || this.nextPageId() > 255
        || missing;
      if (merge) merge.disabled = missing;
    };
    for (const [key, role] of Object.entries(roles)) {
      const picker = entity(`builder-role-${key}`, role.domains, this.entities[key] || "",
        value => { this.entities[key] = value; updateAdd(); }, { ...role, optional: !role.required });
      create.append(field(role.label, picker));
      if (picker.options.length === 1) {
        create.append(el("p", "No Home Assistant entities support this role.", { class: "muted" }));
      }
    }
    if (this.template !== "blank") {
      const note = ["tv", "music"].includes(this.template)
        ? "If volume is left empty, the main device handles volume when supported."
        : "The template adds commands supported by the selected entity.";
      create.append(el("p", note, { class: "muted" }));
    }
    updateAdd();
    const actions = el("div", undefined, { class: "builder-row" });
    actions.append(add);
    if (merge) {
      merge.id = "builder-merge-template";
      actions.append(merge);
      create.append(el("p", "Add missing controls while keeping the existing bindings.",
        { class: "muted" }));
    }
    create.append(actions);
    return create;
  }

  renderItems(tools) {
    const { el, field, button, group, select, editText } = tools;
    const page = this.page;
    const groupEl = group("Screen items");
    groupEl.append(field("Screen layout", select("builder-layout", [["tiles", "Tiles"], ["list", "List"]],
      page.layout ?? "tiles", layout => {
        this.upgrade();
        page.layout = layout;
        this.changed();
      })));
    const items = page.items ?? [];
    const add = button("Add screen item", () => {
      const legacyMenu = page.mode === "menu";
      this.upgrade();
      const id = page.next_item_id++;
      page.items.push({ id, label: "New item" });
      if (legacyMenu) page.dpad = "cursor";
      this.item = id;
      this.changed();
      this.draw("item-label");
    }, items.length >= this.schema.max_items || page.next_item_id > 255);
    add.id = "item-add";
    groupEl.append(add);
    if (!items.length) return groupEl;
    if (roleOf(page) !== "cursor") {
      groupEl.append(el("p", "Set D-pad and OK to Screen cursor to make these items selectable.", { class: "muted" }));
    }
    const index = Math.max(0, items.findIndex(item => item.id === this.item));
    const item = items[index];
    const picker = select("builder-item", items.map(({ id, label }) => [id, label || "Untitled item"]), item.id, id => {
      this.item = Number(id);
      this.draw("builder-item");
    });
    const label = editText(item.label, value => {
      item.label = value;
      picker.selectedOptions[0].textContent = value || "Untitled item";
      this.changed();
    }, { id: "item-label", maxlength: "16" });
    const commands = el("div", undefined, { class: "builder-row" });
    const move = (delta) => {
      [items[index], items[index + delta]] = [items[index + delta], items[index]];
      this.item = item.id;
      this.changed();
      this.draw("builder-item");
    };
    commands.append(button("Move up", () => move(-1), index === 0),
      button("Move down", () => move(1), index === items.length - 1),
      button("Remove item", () => {
        items.splice(index, 1);
        this.item = items[Math.min(index, items.length - 1)]?.id;
        this.changed();
        this.draw(items.length ? "builder-item" : "item-add");
      }));
    groupEl.append(field("Edit screen item", picker), field("Item label", label),
      this.iconPicker(tools, "item-icon", "Item icon", item.icon, value => setIcon(item, value)), commands);
    this.renderBinding(groupEl, tools, item, `item-${item.id}`, "item", "Item", change => {
      change(item);
      this.changed();
    });
    return groupEl;
  }

  renderKeys(tools) {
    const { el, field, group, select, buttons, editText } = tools;
    const page = this.page;
    const controls = group("Physical keys");
    const role = roleOf(page);
    controls.append(field("D-pad and OK", select("builder-dpad",
      [["none", "Unassigned"], ["cursor", "Screen cursor · Move and select"], ["device", "Assigned device commands"]],
      role, dpad => {
        this.upgrade();
        page.dpad = dpad;
        this.changed();
        this.draw("builder-dpad");
      })));
    controls.append(el("p", "Power, the SwitchBot key, and the wheel stay under firmware control.", { class: "muted" }));
    controls.append(field("Button", select("builder-key", this.schema.device_keys.map(key => [key, buttons[key]]),
      this.key, key => { this.key = key; this.draw("builder-key"); })));
    const key = this.key;
    const control = page.controls[key] ?? (page.mode && key === "back" ? { back: true } : {});
    const update = change => {
      if (this.draft.version === 1 && !this.schema.soft_keys.includes(key)
          && (page.mode === "menu" || key === "back")) this.upgrade();
      const binding = page.controls[key] ??= {};
      change(binding);
      if (!Object.keys(binding).length) delete page.controls[key];
      this.changed();
    };
    if (role !== "device" && this.schema.dpad_keys.includes(key)) {
      controls.append(el("p", "This key uses the page’s D-pad role. Assign device commands to edit its binding.",
        { class: "muted" }));
      return controls;
    }
    controls.append(field("Button label", editText(control.label || "", label => {
      update(binding => {
        if (label.trim()) binding.label = label;
        else delete binding.label;
      });
    }, { maxlength: "16" })));
    if (this.schema.soft_keys.includes(key)) {
      controls.append(this.iconPicker(tools, "button-icon", "Caption icon", control.icon, value => {
        const binding = page.controls[key] ??= { label: buttons[key] };
        setIcon(binding, value);
      }));
    }
    this.renderBinding(controls, tools, control, key, "builder", "Button", change => update(binding => {
      change(binding);
      if (behaviorOf(binding) && !binding.label && this.schema.soft_keys.includes(key)) binding.label = buttons[key];
    }));
    return controls;
  }

  renderBinding(root, { field, button, select, entity }, control, key, prefix, label, update) {
    const behavior = behaviorOf(control);
    const id = `${prefix}-behavior`;
    root.append(field(`${label} behavior`, select(id, [
      ["", "None"], ["link", "Navigation"], ["back", "Back"], ["action", "Home Assistant action"],
    ], behavior, next => {
      update(binding => {
        delete binding.link;
        delete binding.back;
        delete binding.action;
        if (next === "link") binding.link = null;
        if (next === "back") binding.back = true;
        if (next === "action") binding.action = { kind: "switch", target: "" };
      });
      this.draw(id);
    })));
    if (behavior === "link") {
      root.append(button("Assign destination in Flow Design", () => {
        this.route = `${this.selected}-${key}`;
        this.routeNotice = "";
        this.showWorkspace("flow");
        this.host.$(`#source-${this.route}`)?.focus();
      }));
    }
    if (behavior === "action") {
      const { kind, target } = control.action;
      const actionId = `${prefix}-action`;
      root.append(field("Action", select(actionId, Object.entries(this.schema.actions).map(([id, item]) => [id, item.label]),
        kind, action => {
          update(binding => { binding.action = { kind: action, target: "" }; });
          this.draw(actionId);
        })));
      const { domain, feature } = this.schema.actions[kind];
      const targetId = `${prefix}-target`;
      root.append(field("Action entity", entity(targetId, domain, target, target => {
        update(binding => {
          if (kind === "input_select") binding.action = { kind, target };
          else binding.action.target = target;
        });
        if (kind === "input_select") this.draw(targetId);
      }, { feature })));
      if (kind === "input_select" && target) {
        const reported = this.states()[target]?.attributes.options;
        const options = Array.isArray(reported) ? reported.filter(value => typeof value === "string") : [];
        for (const [name, label, unset] of [["primary", "Primary option", "Select an option"],
          ["alternate", "Alternate option", "None"]]) {
          const saved = control.action[name];
          const index = options.indexOf(saved);
          const stale = saved !== undefined && index < 0;
          const choices = [["", unset], ...options.map((value, i) => [String(i), value || "(Empty option)"])];
          if (stale) choices.push(["stale", `${saved || "(Empty option)"} (Unavailable)`]);
          const picker = select(`${prefix}-${name}`, choices, stale ? "stale" : index < 0 ? "" : index,
            value => update(binding => {
              if (value === "") delete binding.action[name];
              else binding.action[name] = options[Number(value)];
            }));
          picker.required = name === "primary";
          if (stale) picker.options[picker.options.length - 1].disabled = true;
          root.append(field(label, picker));
        }
      }
    }
  }

  renderFlow(root, tools) {
    const { el, field, button, group, select, buttons } = tools;
    const previous = this.host.$(".flow-viewport");
    const scroll = [previous?.scrollLeft ?? 0, previous?.scrollTop ?? 0];
    this.flowZoom ??= 1;
    const pages = this.pageOptions();
    const home = select("builder-entry", pages, this.draft.entry, id => {
      this.draft.entry = Number(id);
      this.testStack = [frame(this.draft.entry)];
      this.changed();
      this.draw("builder-entry");
    });
    const creation = el("details", undefined, { class: "flow-create" });
    creation.open = this.host.$(".flow-create")?.open ?? false;
    creation.append(el("summary", "Add page"), this.renderCreation(tools));
    const routes = el("details", undefined, { class: "flow-routes" });
    routes.open = this.host.$(".flow-routes")?.open ?? false;
    routes.append(el("summary", "Route controls"));
    const viewport = el("div", undefined, { class: "flow-viewport", tabindex: "0", "aria-label": "Page flow canvas" });
    const board = el("div", undefined, { class: "flow-board" });
    board.style.zoom = this.flowZoom;
    viewport.append(board);
    const cards = new Map(), edges = [], handles = [];
    const message = el("p", undefined, { class: "muted", role: "status" });
    let selectedBinding;
    const assign = (control, id, message, focus) => {
      control.link = id;
      this.route = null;
      this.routeNotice = message;
      this.changed();
      this.draw(focus);
    };
    for (const [id, page] of Object.entries(this.draft.pages)) {
      const title = page.title || "Untitled";
      const card = el("article", undefined, { class: "flow-card", "data-page-card": id });
      const head = el("div", undefined, { class: "flow-card-head" });
      const destination = button(title, () => {
        if (selectedBinding) {
          const activeRoute = this.route;
          assign(selectedBinding, Number(id), `Connected to ${title}.`, `source-${activeRoute}`);
        } else {
          this.selectPage(Number(id));
          this.showWorkspace("page");
          this.host.$("#builder-title").focus();
        }
      });
      destination.id = `card-${id}`;
      destination.className = "flow-page-name";
      const move = button("", () => {});
      move.className = "flow-handle";
      move.setAttribute("aria-label", `Move ${title} card`);
      move.setAttribute("aria-describedby", "flow-move-help");
      move.append(el("span", undefined, { class: "flow-grip", "aria-hidden": "true" }));
      handles.push([move, card, id]);
      head.append(destination, move);
      const status = el("p", this.draft.entry === Number(id) ? "Home" : "", { class: "flow-card-status" });
      card.append(head, status);
      if (this.draft.entry !== Number(id)) {
        const setHome = button("Set as Home", () => { home.value = id; home.onchange(); });
        card.append(setHome);
      }
      cards.set(Number(id), card);
      for (const [key, control] of [
        ...Object.entries(page.controls),
        ...(page.items ?? []).map(item => [`item-${item.id}`, item]),
      ]) {
        if (behaviorOf(control) !== "link") continue;
        const item = key.startsWith("item-");
        const type = item ? "Screen item" : this.schema.soft_keys.includes(key) ? `Soft ${buttons[key]}` : buttons[key];
        const name = control.label ? `${type} · ${control.label}` : type;
        const active = item ? roleOf(page) === "cursor" : !this.schema.dpad_keys.includes(key) || roleOf(page) === "device";
        const routeKey = `${id}-${key}`;
        const targetPage = this.draft.pages[control.link];
        const spec = control.link == null ? "Unassigned" : targetPage ? targetPage.title || "Untitled" : `Missing page #${control.link}`;
        const source = button("", () => {
          this.route = this.route === routeKey ? null : routeKey;
          this.routeNotice = "";
          this.draw(`source-${routeKey}`);
        });
        source.id = `source-${routeKey}`;
        source.className = "flow-source";
        source.setAttribute("aria-pressed", String(this.route === routeKey));
        source.append(el("span", name), el("span", `${spec}${active ? "" : " · Inactive"}`, { class: "muted" }));
        if (control.link == null || !this.draft.pages[control.link]) source.classList.add("flow-unresolved");
        if (this.route === routeKey) selectedBinding = control;
        card.append(source);
        if (this.draft.pages[control.link]) edges.push({ source, destination: control.link, self: Number(id) === control.link, active });
        const options = [["", "Unassigned"], ...pages];
        if (control.link !== null && !this.draft.pages[control.link]) options.push([String(control.link), spec]);
        const routeId = `route-${routeKey}`;
        const node = select(routeId, options, control.link ?? "", choice => {
          assign(control, choice ? Number(choice) : null, choice ? "Connection updated." : "Connection removed.", routeId);
        });
        const row = field(`${title} · ${name}${active ? "" : " · Inactive"}`, node);
        row.className = "flow-route";
        routes.append(row);
      }
      board.append(card);
    }
    if (!routes.querySelector("select")) {
      routes.append(el("p", "Set a key or screen item to Navigation in Page Designer to connect pages.", { class: "muted" }));
    }
    viewport.classList.toggle("flow-selecting", Boolean(selectedBinding));
    message.textContent = selectedBinding ? "Select a destination page card." :
      this.routeNotice || "Select a navigation source, then a destination page.";
    const actions = el("div", undefined, { class: "builder-row flow-actions" });
    const zoom = (value, focus) => { this.flowZoom = value; this.draw(focus); };
    const zoomOut = button("Zoom out", () => zoom(this.flowZoom - .25,
      this.flowZoom <= .75 ? "flow-zoom-in" : "flow-zoom-out"), this.flowZoom <= .5);
    const zoomIn = button("Zoom in", () => zoom(this.flowZoom + .25,
      this.flowZoom >= 1 ? "flow-zoom-out" : "flow-zoom-in"), this.flowZoom >= 1.25);
    zoomOut.id = "flow-zoom-out";
    zoomIn.id = "flow-zoom-in";
    actions.append(zoomOut, zoomIn, button("Reset arrangement", () => {
      if (Object.keys(this.draft.flow_positions ?? {}).length) {
        delete this.draft.flow_positions;
        this.dirty = true;
        this.notice("Unsaved draft");
      }
      zoom(1, "flow-zoom-out");
    }));
    if (selectedBinding) {
      const activeRoute = this.route;
      actions.append(button("Remove selected link", () => {
        assign(selectedBinding, null, "Connection removed.", `source-${activeRoute}`);
      }, selectedBinding.link == null));
    }
    const packageGroup = group("Device package");
    const summary = el("div", undefined, { id: "flow-package", class: "builder-detail", role: "status" });
    const download = button("Export device package", () => this.exportPackage(), true);
    download.id = "flow-download";
    packageGroup.append(summary, download, el("p", "Export the layout for offline use.", { class: "muted" }));
    const toolbar = el("div", undefined, { class: "flow-toolbar" });
    toolbar.append(field("Home page", home), creation);
    const moveHelp = el("p", "Drag a card by its handle or focus the handle and use the arrow keys.",
      { id: "flow-move-help", class: "muted" });
    root.replaceChildren(toolbar, message, moveHelp, viewport, actions, routes, packageGroup);
    const redraw = () => this.drawEdges(board, cards, edges);
    for (const [handle, card, id] of handles) this.moveCard(handle, card, id, board, viewport, redraw);
    redraw();
    viewport.scrollTo(...scroll);
    this.refreshFlow();
  }

  moveCard(handle, card, id, board, viewport, redraw) {
    const auto = { x: card.offsetLeft, y: card.offsetTop };
    let position = this.draft.flow_positions?.[id] ?? auto;
    let drag, frameId;
    const place = ({ x, y }) => { card.style.translate = `${x - auto.x}px ${y - auto.y}px`; };
    const limit = coordinate => Math.min(this.schema.max_flow_coordinate, Math.max(0, Math.round(coordinate)));
    const commit = (next) => {
      if (next.x === position.x && next.y === position.y) return;
      position = next;
      (this.draft.flow_positions ??= {})[id] = next;
      this.dirty = true;
      this.notice("Unsaved draft");
    };
    place(position);
    handle.onkeydown = event => {
      const delta = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] }[event.key];
      if (!delta || this.busy || drag || event.altKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      commit({ x: limit(position.x + delta[0]), y: limit(position.y + delta[1]) });
      place(position);
      redraw();
      handle.scrollIntoView({ block: "nearest", inline: "nearest" });
    };
    const pointerInBoard = (x, y) => {
      const bounds = board.getBoundingClientRect();
      return { x: (x - bounds.left) / this.flowZoom, y: (y - bounds.top) / this.flowZoom };
    };
    const pan = (coordinate, start, end) => {
      if (coordinate >= start - 24 && coordinate < start + 24) return -10;
      if (coordinate <= end + 24 && coordinate > end - 24) return 10;
      return 0;
    };
    const updateDrag = (panViewport) => {
      frameId = null;
      if (!drag?.active || !card.isConnected) return;
      const bounds = viewport.getBoundingClientRect();
      const left = panViewport ? pan(drag.clientX, bounds.left, bounds.right) : 0;
      const top = panViewport ? pan(drag.clientY, bounds.top, bounds.bottom) : 0;
      if (left || top) viewport.scrollBy(left, top);
      const pointer = pointerInBoard(drag.clientX, drag.clientY);
      const spot = { x: limit(position.x + pointer.x - drag.start.x), y: limit(position.y + pointer.y - drag.start.y) };
      if (drag.spot.x === spot.x && drag.spot.y === spot.y) return;
      drag.spot = spot;
      place(spot);
      redraw();
      if (left || top) frameId = requestAnimationFrame(() => updateDrag(true));
    };
    handle.onpointerdown = event => {
      if (event.button !== 0 || !event.isPrimary || this.busy || drag) return;
      handle.focus({ preventScroll: true });
      handle.setPointerCapture(event.pointerId);
      drag = { id: event.pointerId, start: pointerInBoard(event.clientX, event.clientY),
        clientX: event.clientX, clientY: event.clientY, spot: position, active: false };
    };
    handle.onpointermove = event => {
      if (event.pointerId !== drag?.id) return;
      if (!drag.active) {
        if (Math.hypot(event.clientX - drag.clientX, event.clientY - drag.clientY) < 4) return;
        drag.active = true;
        card.classList.add("flow-dragging");
      }
      drag.clientX = event.clientX;
      drag.clientY = event.clientY;
      frameId ??= requestAnimationFrame(() => updateDrag(true));
    };
    const finish = (event, apply) => {
      if (event.pointerId !== drag?.id) return;
      cancelAnimationFrame(frameId);
      if (apply && drag.active && card.isConnected && !this.busy) {
        updateDrag(false);
        commit(drag.spot);
      } else if (drag.active && card.isConnected) {
        place(position);
        redraw();
      }
      drag = null;
      frameId = null;
      card.classList.remove("flow-dragging");
    };
    handle.onpointerup = event => finish(event, true);
    handle.onpointercancel = handle.onlostpointercapture = event => finish(event, false);
  }

  drawEdges(board, cards, edges) {
    board.querySelector("svg")?.remove();
    const svg = (tag, attrs) => {
      const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
      for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
      return node;
    };
    const bounds = board.getBoundingClientRect(), scale = this.flowZoom;
    const canvas = svg("svg", { "aria-hidden": "true", width: board.scrollWidth + 32, height: board.scrollHeight + 32 });
    const point = (rect, side) => (rect[side] - bounds[side === "top" ? "top" : "left"]) / scale;
    for (const { source, destination, self, active } of edges) {
      const from = source.getBoundingClientRect(), to = cards.get(destination).getBoundingClientRect();
      const rightward = self || from.left <= to.left;
      const x = point(from, rightward ? "right" : "left");
      const y = point(from, "top") + from.height / scale / 2;
      const endX = point(to, self || !rightward ? "right" : "left");
      const endY = point(to, "top") + 27;
      const reach = self ? endX + 34 : (endX + x) / 2;
      const tip = endX + (self || !rightward ? 7 : -7);
      canvas.append(svg("path", {
        d: `M ${x},${y} C ${reach},${y} ${reach},${endY} ${tip},${endY} L ${endX},${endY} M ${tip},${endY - 4} L ${endX},${endY} L ${tip},${endY + 4}`,
        class: active ? "flow-edge" : "flow-edge flow-edge-inactive",
      }));
    }
    board.prepend(canvas);
  }

  async refreshFlow() {
    const summary = this.host.$("#flow-package");
    if (!summary) return;
    const { ownerDocument } = summary;
    const line = (text, css = "muted") => {
      const p = ownerDocument.createElement("p");
      p.textContent = text;
      p.className = css;
      return p;
    };
    const download = this.host.$("#flow-download");
    download.disabled = true;
    summary.textContent = "Checking reachable pages…";
    const epoch = this.epoch, draft = this.draft;
    try {
      const result = await this.call("draft_compile", { draft });
      if (epoch !== this.epoch || !summary.isConnected) return;
      const names = ids => ids.map(id => `${draft.pages[id].title || "Untitled"} (#${id})`).join(", ") || "None";
      summary.replaceChildren(line(`Reachable pages · ${names(result.reachable)}`),
        line(`Unreachable pages · ${names(result.omitted)}`));
      for (const card of this.host.shadowRoot.querySelectorAll("[data-page-card]")) {
        const id = Number(card.dataset.pageCard);
        card.querySelector(".flow-card-status").textContent = id === draft.entry ? "Home"
          : result.omitted.includes(id) ? "Orphan · Unreachable" : "Reachable";
        card.classList.toggle("flow-orphan", result.omitted.includes(id));
      }
      summary.append(line(`Layout v${result.layout_version}${result.layout_version > 1 ? " · Editor preview only" : ""}`));
      if (result.blocked_reason) {
        summary.append(line(result.blocked_reason, "builder-error"));
        const route = result.routes.find(route => route.reachable && route.active !== false && route.status !== "linked");
        if (route) {
          const repair = ownerDocument.createElement("button");
          repair.type = "button";
          repair.textContent = "Go to first unresolved link";
          repair.onclick = () => {
            const key = route.button ?? `item-${route.item}`;
            this.host.$(`#source-${route.source}-${key}`)?.focus();
          };
          summary.append(repair);
        }
      } else {
        summary.append(line(`${result.bytes.toLocaleString()} / ${this.schema.max_layout.toLocaleString()} bytes`),
          line(`SHA-256 · ${result.layout_sha256}`));
      }
      download.disabled = Boolean(result.blocked_reason);
    } catch (error) {
      if (epoch === this.epoch && summary.isConnected) {
        summary.replaceChildren(line(error.message || "Could not check the device package.", "builder-error"));
      }
    }
  }

  async exportPackage() {
    await this.withDraft("Compiling device package…", async () => {
      const result = await this.call("draft_compile", { draft: this.draft, export: true });
      if (!result.package) throw new Error(result.blocked_reason || "The package could not be compiled.");
      this.download("almost-universal-layout.json", Uint8Array.from(atob(result.package), byte => byte.charCodeAt(0)));
      this.notice(`Exported ${result.reachable.length} reachable pages · ${result.bytes.toLocaleString()} bytes`);
    });
  }

  renderTestControls(root, { el, field, button, group, select }) {
    const navigation = group("Preview page");
    const pages = this.pageOptions();
    navigation.append(field("Inspect page", select("preview-page-choice", pages, this.previewId,
      id => this.navigate(Number(id), true))), button("Start at Home", () => this.navigate(this.draft.entry, true)));
    const testing = group("Test mode");
    const mode = button("Arm Live Test", () => this.setLive(!this.testToken));
    mode.id = "builder-live";
    const status = el("p", undefined, { id: "builder-live-status", class: "muted", role: "status" });
    const entry = button("Test On entry", () => this.testToken ? this.runLive({ entry: true }) : this.preview({ entry: true }));
    entry.id = "builder-entry-test";
    testing.append(status, mode, entry);
    root.replaceChildren(navigation, testing);
  }

  async setLive(armed) {
    if (armed && this.workspace !== "preview") return;
    const attempt = this.armAttempt = (this.armAttempt || 0) + 1;
    this.testToken = null;
    this.arming = armed;
    this.result = "";
    this.host.renderPreview();
    try {
      const { token } = await this.call("draft_test_mode", { armed });
      if (this.armAttempt !== attempt) return;
      this.testToken = token;
      this.pressId = 0;
    } catch (error) {
      if (this.armAttempt !== attempt) return;
      this.result = error.message || "Could not change Live Test mode.";
    } finally {
      if (this.armAttempt === attempt) {
        this.arming = false;
        this.host.renderPreview();
      }
    }
  }

  disarm() {
    if (this.testToken || this.arming) this.setLive(false);
  }

  resetLive() {
    if (!this.testToken && !this.arming) return;
    this.armAttempt++;
    this.arming = false;
    this.testToken = null;
    this.result = "Connection changed. Arm Live Test again to run a command.";
    this.host.renderPreview();
  }

  setOffline(offline) {
    if (this.offline === offline) return;
    this.offline = offline;
    if (offline) {
      this.showHandheldStatus(this.revision, this.handheld);
      this.epoch++;
      this.resetLive();
      this.host.renderPreview();
    }
  }

  async runLive(gesture) {
    if (this.workspace !== "preview" || !this.testToken || this.testBusy || this.busy) return;
    const token = this.testToken, epoch = this.epoch;
    this.testBusy = true;
    this.result = "Waiting for Home Assistant…";
    this.host.renderPreview();
    try {
      const result = await this.call("draft_test_press", {
        draft: this.draft, page_id: this.previewId, token, press_id: ++this.pressId, ...gesture,
      });
      if (this.testToken !== token) return;
      if (result.status === "disarmed") this.testToken = null;
      if (epoch === this.epoch) this.result = this.describeAction(result, gesture.entry);
    } catch (error) {
      if (this.testToken === token && epoch === this.epoch) this.result = error.message || "Live Test failed.";
    } finally {
      this.testBusy = false;
      this.host.renderPreview();
    }
  }

  describeAction(action, entry = false) {
    const binding = action.label ? `${entry ? "On entry · " : ""}${action.label} · ${action.target}. ` : "";
    return `${binding}${action.message}`;
  }

  previewItem(el, item, focus) {
    const label = item.label || "Untitled item";
    const cursor = roleOf(this.previewPage) === "cursor";
    const node = cursor ? el("button", undefined,
      { type: "button", class: "tile", "data-item": item.id, tabindex: item === focus ? "0" : "-1" })
      : el("span", undefined, { class: "tile" });
    const icon = this.icon(item.icon);
    if (icon) node.append(icon);
    node.append(el("span", label));
    node.title = label;
    if (item === focus) node.setAttribute("aria-current", "true");
    if (cursor) node.onclick = () => this.chooseItem(item);
    return node;
  }

  renderItemGrid(body, el, page, items, focus) {
    const layout = page.layout === "list" ? "builder-items-list"
      : this.itemColumns(page) === 3 ? "template-items-three" : "";
    const grid = el("div", undefined, { class: `tiles builder-items ${layout}` });
    for (const item of items) grid.append(this.previewItem(el, item, focus));
    body.append(grid);
  }

  itemColumns(page) {
    if (page.layout === "list") return 1;
    if (page.presentation === "fan" && page.items.length === 3) return 3;
    return 2;
  }

  renderPreview({ el, buttons, softKeys }) {
    const h = this.host;
    if (this.workspace === "flow") return;
    const page = this.previewPage, role = roleOf(page);
    const current = h.shadowRoot.activeElement;
    const statusText = this.testToken ? "Live Test armed" : "Draft simulation";
    const modeText = { cursor: "Screen cursor", device: "Device controls", none: "Soft keys" }[role];
    h.$(".status").textContent = page.presentation ? `${modeText} · ${statusText}` : statusText;
    const lcd = h.$(".lcd");
    lcd.classList.toggle("template-lcd", Boolean(page.presentation));
    const themes = this.themes;
    const theme = themes[page.theme] ?? themes[this.draft.default_theme] ?? themes[defaultTheme];
    if (theme) applyPalette(lcd, theme.colors);
    if (this.workspace === "preview") {
      h.$("#preview-page-choice").value = String(this.previewId);
      const toggle = h.$("#builder-live");
      toggle.disabled = this.arming || this.offline;
      toggle.textContent = this.arming ? "Arming…" : this.testToken ? "Disarm Live Test" : "Arm Live Test";
      const status = h.$("#builder-live-status");
      status.replaceChildren(el("strong", this.testToken ? "Live Test armed" : "Simulation",
        this.testToken ? { class: "live-mode" } : {}));
      status.append(this.testToken ? " Virtual action buttons send real Home Assistant commands."
        : " Test presses show what would run. Arming Live Test enables real commands.");
      const entry = h.$("#builder-entry-test");
      entry.hidden = !page.on_entry?.target;
      entry.disabled = this.arming || this.testBusy;
      entry.textContent = this.testToken ? "Run On entry action" : "Simulate On entry action";
    }
    const body = h.$(".body");
    body.classList.add("builder-preview-body");
    body.classList.toggle("builder-template-display", Boolean(page.presentation));
    const scroll = body.scrollTop;
    const title = el("h3", undefined, { class: "builder-screen-title" });
    const pageIcon = this.icon(page.icon);
    if (pageIcon) title.append(pageIcon);
    title.append(el("span", page.title || "Untitled", { class: page.title.length > 14 ? "long-screen-title" : "" }));
    body.replaceChildren(title);
    const items = page.items ?? [];
    const focus = this.focusedItem();
    if (items.length) this.renderItemGrid(body, el, page, items, focus);
    if (current?.dataset.item) body.querySelector('[aria-current="true"]')?.focus({ preventScroll: true });
    const cursorStatus = h.$("#cursor-status");
    const selected = focus ? `Selected ${focus.label || "Untitled item"}` : "";
    if (cursorStatus.textContent !== selected) cursorStatus.textContent = selected;
    body.scrollTop = scroll;
    const captions = h.$(".captions");
    captions.hidden = false;
    captions.replaceChildren(...softKeys.map(key => {
      const control = page.controls[key];
      const label = el("span", undefined, { class: "caption-slot" });
      if (!control?.label) return label;
      const icon = this.icon(control?.icon);
      if (page.presentation) {
        const glyph = el("span", buttons[key], { class: "caption-letter", "aria-hidden": "true" });
        if (icon) glyph.append(icon);
        label.append(glyph);
      } else if (icon) label.append(icon);
      if (page.presentation && control.back && this.stack.length < 2) {
        label.classList.add("caption-disabled");
      }
      label.append(el("span", control.label));
      return label;
    }));
    for (const [key, button] of Object.entries(h.keys)) {
      const control = this.keyBinding(key);
      const dpad = this.schema.dpad_keys.includes(key);
      button.hidden = !(softKeys.includes(key) || (this.schema.device_keys.includes(key)
        && (page.dpad || page.mode === "device" || (key === "back" && this.stack.length > 1))));
      const behavior = behaviorOf(control);
      button.disabled = button.hidden || (dpad && role !== "device" ? role !== "cursor" || !focus
        : behavior === "back" ? this.stack.length < 2
          : !(behavior === "link" || control.action?.target)
            || (control.action && (this.testBusy || this.arming)));
      button.setAttribute("aria-label", control.label ? `${buttons[key]} · ${control.label}` : buttons[key]);
    }
    h.$("#designer-reset").hidden = this.workspace !== "page" || this.stack.length === 1;
    if ((current?.dataset.key && current.disabled) || (current?.dataset.item && !focus)) {
      h.$(".handset").focus({ preventScroll: true });
    }
    h.$(".feedback").textContent = this.testBusy ? "Sending…" : "";
    h.$("#binding-preview").textContent = this.result;
  }

  keyBinding(key) {
    const page = this.previewPage;
    if (this.schema.dpad_keys.includes(key) && roleOf(page) !== "device") return {};
    return page.controls[key] ?? (key === "back" && page.mode ? { back: true } : {});
  }

  focusedItem() {
    const items = this.previewPage.items ?? [];
    if (roleOf(this.previewPage) !== "cursor" || !items.length) return;
    const item = items.find(item => item.id === this.view.focus) ?? items[0];
    this.view.focus = item.id;
    return item;
  }

  moveFocus(key) {
    const page = this.previewPage, items = page.items ?? [], current = items.indexOf(this.focusedItem());
    const columns = this.itemColumns(page);
    const step = { up: -columns, down: columns, left: -1, right: 1 }[key];
    const index = current + step;
    if (!items[index]) return;
    if ((key === "left" || key === "right") && Math.floor(index / columns) !== Math.floor(current / columns)) return;
    this.view.focus = items[index].id;
    this.host.renderPreview();
    this.scrollToCursor();
  }

  scrollToCursor() {
    const body = this.host.$(".body");
    const item = body.querySelector('[aria-current="true"]');
    if (!item) return;
    if (item.offsetTop < body.scrollTop) body.scrollTop = item.offsetTop;
    if (item.offsetTop + item.offsetHeight > body.scrollTop + body.clientHeight) {
      body.scrollTop = item.offsetTop + item.offsetHeight - body.clientHeight;
    }
  }

  navigate(id, reset = false) {
    if (reset && this.draft.pages[id]) this.stack.splice(0, this.stack.length, frame(id));
    else if (id && id !== this.previewId) this.stack.push(frame(id));
    else if (!id && this.stack.length > 1) this.stack.pop();
    else return;
    this.epoch++;
    this.result = "";
    this.host.$(".body").scrollTop = 0;
    this.host.renderPreview();
    this.scrollToCursor();
  }

  chooseItem(item) {
    if (!item || this.workspace === "flow" || this.busy || roleOf(this.previewPage) !== "cursor") return;
    this.view.focus = item.id;
    this.host.renderPreview();
    this.activate(item, { item_id: item.id });
  }

  press(key) {
    if (this.workspace === "flow" || this.busy || !this.host.keys[key] || this.host.keys[key].disabled) return;
    if (this.schema.dpad_keys.includes(key) && roleOf(this.previewPage) === "cursor") {
      if (key === "ok") this.chooseItem(this.focusedItem());
      else this.moveFocus(key);
      return;
    }
    this.activate(this.keyBinding(key), { button_id: key });
  }

  activate(control, gesture) {
    if (behaviorOf(control) === "link") {
      const source = this.previewId;
      if (!this.draft.pages[control.link]) {
        this.result = control.link === null ? "Assign this navigation control in Flow Design."
          : `This navigation control points to missing page #${control.link}.`;
        this.host.renderPreview();
        return;
      }
      this.navigate(control.link);
      if (source !== this.previewId && this.previewPage.on_entry?.target) this.previewEntry(source, gesture);
    } else if (control.back && this.stack.length > 1) {
      this.navigate();
    } else if (control.action?.target) {
      if (this.workspace === "preview" && this.testToken) this.runLive(gesture);
      else this.preview(gesture);
    }
  }

  async previewEntry(source, gesture) {
    const epoch = this.epoch;
    const request = this.actionRequest = ++this.request;
    try {
      const { entry_action: action } = await this.call("draft_preview", {
        draft: this.draft, page_id: source, ...gesture,
      });
      if (epoch !== this.epoch || request !== this.actionRequest || !action) return;
      this.result = this.describeAction(action, true);
    } catch (error) {
      if (epoch !== this.epoch || request !== this.actionRequest) return;
      this.result = error.message || "Entry action preview unavailable.";
    }
    this.host.renderPreview();
  }

  async preview(gesture) {
    const request = this.actionRequest = ++this.request, epoch = this.epoch;
    try {
      const response = await this.call("draft_preview", { draft: this.draft, page_id: this.previewId, ...gesture });
      if (epoch !== this.epoch || request !== this.actionRequest) return;
      const action = gesture.entry ? response.entry_action : response.action;
      if (action) this.result = this.describeAction(action, gesture.entry);
    } catch (error) {
      if (epoch !== this.epoch || request !== this.actionRequest) return;
      this.result = error.message || "Preview unavailable.";
    }
    this.host.renderPreview();
  }
}
