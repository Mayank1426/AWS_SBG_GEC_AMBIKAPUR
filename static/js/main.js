/* ==========================================================================
   AWS Student Builder Group - GEC Ambikapur
   Modular Vanilla JavaScript (main.js)
   ========================================================================== */

(() => {
  "use strict";

  const initNavbar = () => {
    const toggle = document.querySelector("[data-nav-toggle]");
    const nav = document.querySelector("[data-nav-menu]");
    if (!toggle || !nav) return;

    const closeNav = () => {
      nav.classList.remove("is-open");
      toggle.setAttribute("aria-expanded", "false");
    };

    toggle.addEventListener("click", () => {
      const open = nav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", String(open));
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeNav();
    });

    window.addEventListener("resize", () => {
      if (window.innerWidth > 1220) closeNav();
    });
  };

  const initDropdowns = () => {
    const dropdowns = document.querySelectorAll("[data-dropdown]");
    if (!dropdowns.length) return;

    const closeAll = (except = null) => {
      dropdowns.forEach((dd) => {
        if (dd !== except) {
          dd.classList.remove("is-open");
          const btn = dd.querySelector("[data-dropdown-toggle]");
          if (btn) btn.setAttribute("aria-expanded", "false");
        }
      });
    };

    dropdowns.forEach((dd) => {
      const btn = dd.querySelector("[data-dropdown-toggle]");
      if (!btn) return;
      btn.addEventListener("click", (event) => {
        event.stopPropagation();
        const isOpen = dd.classList.toggle("is-open");
        btn.setAttribute("aria-expanded", String(isOpen));
        closeAll(isOpen ? dd : null);
      });
    });

    document.addEventListener("click", () => closeAll());
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeAll();
    });
  };

  const initAlerts = () => {
    document.querySelectorAll("[data-alert-close]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const alert = btn.closest(".alert");
        if (alert) alert.remove();
      });
    });
  };

  const initClientSearch = () => {
    document.querySelectorAll("[data-live-search]").forEach((input) => {
      const selector = input.getAttribute("data-live-search");
      const targetItems = document.querySelectorAll(selector);
      const emptyBanner = document.querySelector(
        input.getAttribute("data-empty-target") || "[data-search-empty]"
      );
      if (!targetItems.length) return;

      input.addEventListener("input", () => {
        const term = input.value.trim().toLowerCase();
        let visibleCount = 0;

        targetItems.forEach((item) => {
          const text = (item.getAttribute("data-search-text") || item.textContent || "").toLowerCase();
          const match = !term || text.includes(term);
          item.style.display = match ? "" : "none";
          if (match) visibleCount += 1;
        });

        if (emptyBanner) {
          emptyBanner.style.display = visibleCount === 0 ? "flex" : "none";
        }
      });
    });
  };

  const initLightbox = () => {
    const lightbox = document.querySelector("[data-lightbox]");
    if (!lightbox) return;

    const imgEl = lightbox.querySelector("[data-lightbox-img]");
    const titleEl = lightbox.querySelector("[data-lightbox-title]");
    const captionEl = lightbox.querySelector("[data-lightbox-caption]");
    const closeBtn = lightbox.querySelector("[data-lightbox-close]");

    const close = () => {
      lightbox.classList.remove("is-open");
      document.body.style.overflow = "";
    };

    document.querySelectorAll("[data-lightbox-trigger]").forEach((card) => {
      card.addEventListener("click", () => {
        const src = card.getAttribute("data-src");
        if (!src) return;
        imgEl.src = src;
        imgEl.alt = card.getAttribute("data-title") || "SBG Media";
        titleEl.textContent = card.getAttribute("data-title") || "";
        captionEl.textContent = card.getAttribute("data-caption") || "";
        lightbox.classList.add("is-open");
        document.body.style.overflow = "hidden";
      });
    });

    if (closeBtn) closeBtn.addEventListener("click", close);
    lightbox.addEventListener("click", (event) => {
      if (event.target === lightbox) close();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && lightbox.classList.contains("is-open")) close();
    });
  };

  const initFormValidation = () => {
    const emailPattern = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

    document.querySelectorAll("form[data-validate]").forEach((form) => {
      form.addEventListener("submit", (event) => {
        let valid = true;

        form.querySelectorAll("[required], [data-rule]").forEach((field) => {
          const group = field.closest(".form-group");
          const errorEl = group ? group.querySelector(".form-error") : null;
          const val = (field.value || "").trim();
          let message = "";

          if (field.hasAttribute("required") && !val) {
            message = "This field is required.";
          } else if (val && field.type === "email" && !emailPattern.test(val)) {
            message = "Please enter a valid email address.";
          } else if (val && field.type === "url") {
            try {
              const parsed = new URL(val);
              if (!["http:", "https:"].includes(parsed.protocol)) {
                message = "URL must start with https:// or http://.";
              }
            } catch {
              message = "Please enter a valid URL starting with https://.";
            }
          } else if (val && field.hasAttribute("minlength")) {
            const minLen = Number(field.getAttribute("minlength"));
            if (val.length < minLen) {
              message = `Please enter at least ${minLen} characters.`;
            }
          }

          if (group) {
            group.classList.toggle("has-error", Boolean(message));
          }
          if (errorEl) {
            errorEl.textContent = message;
          }
          if (message) valid = false;
        });

        if (!valid) {
          event.preventDefault();
          const firstError = form.querySelector(".has-error .form-control");
          if (firstError) firstError.focus();
        }
      });

      form.querySelectorAll(".form-control").forEach((field) => {
        field.addEventListener("input", () => {
          const group = field.closest(".form-group");
          if (group && group.classList.contains("has-error")) {
            group.classList.remove("has-error");
          }
        });
      });
    });
  };

  const initPasswordToggle = () => {
    document.querySelectorAll("[data-password-toggle]").forEach((btn) => {
      const targetId = btn.getAttribute("data-target");
      const input = targetId ? document.getElementById(targetId) : null;
      if (!input) return;

      const showIcon = btn.querySelector("[data-icon-show]");
      const hideIcon = btn.querySelector("[data-icon-hide]");

      btn.addEventListener("click", () => {
        const reveal = input.type === "password";
        input.type = reveal ? "text" : "password";
        btn.setAttribute("aria-label", reveal ? "Hide password" : "Show password");
        btn.setAttribute("aria-pressed", String(reveal));
        if (showIcon) showIcon.style.display = reveal ? "none" : "";
        if (hideIcon) hideIcon.style.display = reveal ? "" : "none";
      });
    });
  };

  const initHeroSlider = () => {
    document.querySelectorAll("[data-hero-slider]").forEach((slider) => {
      const slides = Array.from(slider.querySelectorAll(".hero-slide"));
      if (slides.length <= 1) return;

      const dots = Array.from(slider.querySelectorAll("[data-slide-dot]"));
      const prevBtn = slider.querySelector("[data-slide-prev]");
      const nextBtn = slider.querySelector("[data-slide-next]");
      const intervalMs = Math.max(2000, Number(slider.getAttribute("data-interval")) || 4000);

      let index = slides.findIndex((s) => s.classList.contains("is-active"));
      if (index < 0) index = 0;
      let timer = null;

      const show = (nextIdx) => {
        index = (nextIdx + slides.length) % slides.length;
        slides.forEach((s, i) => s.classList.toggle("is-active", i === index));
        dots.forEach((d, i) => d.classList.toggle("is-active", i === index));
      };

      const start = () => {
        stop();
        timer = window.setInterval(() => show(index + 1), intervalMs);
      };

      const stop = () => {
        if (timer !== null) {
          window.clearInterval(timer);
          timer = null;
        }
      };

      if (prevBtn) {
        prevBtn.addEventListener("click", () => {
          show(index - 1);
          start();
        });
      }
      if (nextBtn) {
        nextBtn.addEventListener("click", () => {
          show(index + 1);
          start();
        });
      }
      dots.forEach((dot, i) => {
        dot.addEventListener("click", () => {
          show(i);
          start();
        });
      });

      slider.addEventListener("mouseenter", stop);
      slider.addEventListener("mouseleave", start);
      start();
    });
  };

  const initAnnouncementPopup = () => {
    const popup = document.querySelector("[data-sbg-popup]");
    if (!popup) return;
    const closePopup = () => popup.classList.remove("is-open");
    popup.querySelectorAll("[data-sbg-popup-close]").forEach((btn) => {
      btn.addEventListener("click", closePopup);
    });
    popup.addEventListener("click", (event) => {
      if (event.target === popup) closePopup();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && popup.classList.contains("is-open")) closePopup();
    });
  };

  const initThemeSwitcher = () => {
    const wrap = document.querySelector("[data-theme-switcher]");
    if (!wrap) return;
    const nameLabel = wrap.querySelector("[data-theme-name-label]");
    const modeBtn = wrap.querySelector("[data-color-mode-toggle]");
    const modeIcon = wrap.querySelector("[data-mode-icon]");
    const modeLabel = wrap.querySelector("[data-mode-label]");
    const swatches = Array.from(wrap.querySelectorAll("[data-theme-choice]"));
    const STORAGE_KEY = "sbg_bg_theme";
    const MODE_KEY = "sbg_color_mode";
    const ALLOWED = new Set(["lavender", "white", "cream", "mint", "sky"]);

    let currentTheme = "lavender";
    let currentMode = "light";
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      if (raw && ALLOWED.has(raw)) currentTheme = raw;
      const rawMode = sessionStorage.getItem(MODE_KEY);
      if (rawMode === "dark" || rawMode === "light") currentMode = rawMode;
    } catch {}

    const renderState = () => {
      document.documentElement.setAttribute("data-bg-theme", currentTheme);
      document.documentElement.setAttribute("data-color-mode", currentMode);
      const isDark = currentMode === "dark";

      swatches.forEach((btn) => {
        const active = !isDark && btn.getAttribute("data-theme-choice") === currentTheme;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-checked", String(active));
        if (!isDark && active && nameLabel) {
          nameLabel.textContent = btn.getAttribute("data-theme-name") || "Soft Lavender";
        }
      });
      if (isDark && nameLabel) nameLabel.textContent = "Dark Mode";

      if (modeBtn) {
        modeBtn.classList.toggle("is-dark", isDark);
        modeBtn.setAttribute("aria-pressed", String(isDark));
      }
      if (modeIcon) modeIcon.innerHTML = isDark ? "&#9728;" : "&#9790;";
      if (modeLabel) modeLabel.textContent = isDark ? "Light Mode" : "Dark Mode";
    };

    renderState();

    swatches.forEach((btn) => {
      btn.addEventListener("click", () => {
        const choice = btn.getAttribute("data-theme-choice") || "lavender";
        currentTheme = ALLOWED.has(choice) ? choice : "lavender";
        currentMode = "light";
        renderState();
        try {
          sessionStorage.setItem(STORAGE_KEY, currentTheme);
          sessionStorage.setItem(MODE_KEY, currentMode);
        } catch {}
      });
    });

    modeBtn?.addEventListener("click", () => {
      currentMode = currentMode === "dark" ? "light" : "dark";
      renderState();
      try {
        sessionStorage.setItem(MODE_KEY, currentMode);
      } catch {}
    });
  };

  document.addEventListener("DOMContentLoaded", () => {
    initNavbar();
    initDropdowns();
    initAlerts();
    initClientSearch();
    initLightbox();
    initFormValidation();
    initPasswordToggle();
    initHeroSlider();
    initAnnouncementPopup();
    initThemeSwitcher();
  });
})();
