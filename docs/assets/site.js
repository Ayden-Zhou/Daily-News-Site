(() => {
  const renderMath = () => {
    if (!window.katex) return;
    document.querySelectorAll("[data-math]").forEach((node) => {
      if (node.dataset.mathRendered === "true") return;
      const source = node.textContent || "";
      try {
        window.katex.render(source, node, {
          displayMode: node.dataset.display === "true",
          throwOnError: false,
          strict: "ignore",
          trust: false,
        });
        node.dataset.mathRendered = "true";
      } catch (_error) {
        node.classList.add("math-fallback");
      }
    });
  };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", renderMath, { once: true });
  } else {
    renderMath();
  }
})();
