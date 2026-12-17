(() => {
  const dirty = new Set();
  function warnIfUnsaved(event) {
    if (dirty.size) {
      event.preventDefault();
      event.returnValue = "";
    }
  }

  function write(url, method, body) {
    return fetch(url, {
      method,
      redirect: "error",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ body }),
    });
  }

  function bindEditor(editor) {
    const note = editor.closest(".review-note");
    const status = note.querySelector("[data-save-status]");
    const retry = note.querySelector("[data-retry-note]");
    let saved = editor.value;
    let saving = false;
    let timer;

    function trackUnsaved() {
      if (saving || editor.value !== saved) {
        dirty.add(editor);
        window.addEventListener("beforeunload", warnIfUnsaved);
      } else {
        dirty.delete(editor);
        if (!dirty.size) window.removeEventListener("beforeunload", warnIfUnsaved);
      }
    }

    async function save() {
      clearTimeout(timer);
      if (saving || editor.value === saved) return;
      const body = editor.value;
      saving = true;
      retry.hidden = true;
      status.textContent = "Saving...";
      try {
        const response = await write(editor.dataset.reviewNote, "PUT", body);
        if (!response.ok) throw new Error(`Save failed: ${response.status}`);
        saved = body;
        status.textContent = "Saved";
      } catch {
        status.textContent = "Not saved. Retry before leaving this page.";
        retry.hidden = false;
      } finally {
        saving = false;
        trackUnsaved();
        if (saved === body && saved !== editor.value) void save();
      }
    }

    editor.addEventListener("input", () => {
      trackUnsaved();
      if (!saving) {
        retry.hidden = true;
        status.textContent = editor.value === saved ? "Saved" : "Unsaved changes";
      }
      clearTimeout(timer);
      timer = setTimeout(save, 600);
    });
    editor.addEventListener("blur", save);
    retry.addEventListener("click", save);
  }

  document.querySelectorAll("[data-review-log]").forEach(log => {
    const title = log.querySelector("summary");
    const entries = title.nextElementSibling;
    title.addEventListener("pointerenter", event => {
      if (event.pointerType === "mouse") log.open = true;
    });
    log.addEventListener("pointerout", event => {
      if (event.pointerType === "mouse" && !title.contains(event.relatedTarget) &&
          !entries.contains(event.relatedTarget) && !log.contains(document.activeElement)) {
        log.open = false;
      }
    });
    log.addEventListener("focusout", event => {
      if (!title.matches(":hover") && !entries.matches(":hover") && !log.contains(event.relatedTarget)) {
        log.open = false;
      }
    });
  });

  document.querySelectorAll("[data-review-note]").forEach(bindEditor);
  document.querySelectorAll("[data-add-note]").forEach(button => {
    button.addEventListener("click", async () => {
      const actionCell = button.closest("td");
      const status = actionCell.querySelector("[data-add-status]");
      const entries = document.getElementById(button.dataset.reviewEntries);
      button.disabled = true;
      status.textContent = "Starting note...";
      try {
        const response = await write(button.dataset.addNote, "POST", "");
        if (!response.ok) throw new Error(`Create failed: ${response.status}`);
        entries.insertAdjacentHTML("afterbegin", await response.text());
        const editor = entries.firstElementChild.querySelector("[data-review-note]");
        bindEditor(editor);
        entries.closest("[data-review-log]").open = true;
        editor.focus();
        status.textContent = "";
      } catch {
        status.textContent = "Could not start a note. Try Add Note again.";
      } finally {
        button.disabled = false;
      }
    });
  });
})();
