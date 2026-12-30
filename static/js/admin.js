/* ==========================================================================
   AWS Student Builder Group - GEC Ambikapur
   Admin Panel Modular Vanilla JavaScript (admin.js)
   ========================================================================== */

(() => {
  "use strict";

  const initSidebar = () => {
    const toggle = document.querySelector("[data-sidebar-toggle]");
    const sidebar = document.querySelector("[data-admin-sidebar]");
    const backdrop = document.querySelector("[data-sidebar-backdrop]");
    if (!toggle || !sidebar) return;

    const close = () => {
      sidebar.classList.remove("is-open");
      if (backdrop) backdrop.classList.remove("is-open");
      toggle.setAttribute("aria-expanded", "false");
    };

    toggle.addEventListener("click", () => {
      const open = sidebar.classList.toggle("is-open");
      if (backdrop) backdrop.classList.toggle("is-open", open);
      toggle.setAttribute("aria-expanded", String(open));
    });

    if (backdrop) backdrop.addEventListener("click", close);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") close();
    });
    window.addEventListener("resize", () => {
      if (window.innerWidth > 960) close();
    });
  };

  const initProfileMenu = () => {
    const wrap = document.querySelector("[data-profile-menu]");
    if (!wrap) return;
    const btn = wrap.querySelector("[data-profile-toggle]");
    if (!btn) return;

    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = wrap.classList.toggle("is-open");
      btn.setAttribute("aria-expanded", String(open));
    });

    document.addEventListener("click", () => {
      wrap.classList.remove("is-open");
      btn.setAttribute("aria-expanded", "false");
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        wrap.classList.remove("is-open");
        btn.setAttribute("aria-expanded", "false");
      }
    });
  };

  const initConfirmModal = () => {
    const modal = document.querySelector("[data-confirm-modal]");
    if (!modal) return;

    const titleEl = modal.querySelector("[data-confirm-title]");
    const msgEl = modal.querySelector("[data-confirm-message]");
    const okBtn = modal.querySelector("[data-confirm-ok]");
    const cancelBtn = modal.querySelector("[data-confirm-cancel]");
    let pendingForm = null;

    const close = () => {
      modal.classList.remove("is-open");
      pendingForm = null;
    };

    document.querySelectorAll("form[data-confirm]").forEach((form) => {
      form.addEventListener("submit", (event) => {
        if (form.dataset.confirmed === "1") {
          form.dataset.confirmed = "0";
          return;
        }
        event.preventDefault();
        pendingForm = form;
        titleEl.textContent = form.getAttribute("data-confirm-title") || "Confirm Action";
        msgEl.textContent = form.getAttribute("data-confirm") || "Are you sure you want to continue?";
        okBtn.textContent = form.getAttribute("data-confirm-btn") || "Confirm";
        modal.classList.add("is-open");
      });
    });

    okBtn.addEventListener("click", () => {
      if (!pendingForm) return;
      const target = pendingForm;
      close();
      target.dataset.confirmed = "1";
      target.requestSubmit();
    });

    cancelBtn.addEventListener("click", close);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) close();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && modal.classList.contains("is-open")) close();
    });
  };

  const initUploadPreviews = () => {
    document.querySelectorAll("input[type='file'][data-preview-target]").forEach((input) => {
      const target = document.querySelector(input.getAttribute("data-preview-target"));
      if (!target) return;

      input.addEventListener("change", () => {
        const file = input.files && input.files[0];
        if (!file || !file.type.startsWith("image/")) {
          target.classList.remove("is-visible");
          target.removeAttribute("src");
          return;
        }
        const reader = new FileReader();
        reader.onload = (ev) => {
          target.src = ev.target.result;
          target.classList.add("is-visible");
        };
        reader.readAsDataURL(file);
      });
    });
  };

  const initSubmitLoading = () => {
    document.querySelectorAll("form[data-loading]").forEach((form) => {
      form.addEventListener("submit", () => {
        if (form.checkValidity()) {
          const btn = form.querySelector("button[type='submit']");
          if (btn) btn.classList.add("is-submitting");
        }
      });
    });
  };

  document.addEventListener("DOMContentLoaded", () => {
    initSidebar();
    initProfileMenu();
    initConfirmModal();
    initUploadPreviews();
    initSubmitLoading();
  });
})();
