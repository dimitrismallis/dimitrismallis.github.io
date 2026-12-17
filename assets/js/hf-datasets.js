// LOCAL ADDITION (not upstream): live stats for the Hugging Face dataset cards
// (_includes/hf_dataset.liquid). The Hub API allows this site's origin (CORS), so the
// numbers stay current without a rebuild; if a request fails the card keeps its
// name and description and the stats row stays hidden.
(function () {
  "use strict";

  // 4074 -> "4.1k", the same short form the GitHub pin cards use.
  function shortNumber(n) {
    if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + "k";
    return String(n);
  }

  function setStat(card, name, value) {
    var el = card.querySelector('[data-hf-stat="' + name + '"]');
    if (!el) return;
    if (value === undefined || value === null || value === "") {
      el.remove();
    } else {
      el.querySelector("span").textContent = value;
    }
  }

  function load(card) {
    var id = card.getAttribute("data-hf-dataset");
    var url =
      "https://huggingface.co/api/datasets/" +
      id.split("/").map(encodeURIComponent).join("/") +
      "?expand[]=downloadsAllTime&expand[]=likes&expand[]=cardData&expand[]=gated";

    fetch(url)
      .then(function (res) {
        if (!res.ok) throw new Error(res.status);
        return res.json();
      })
      .then(function (data) {
        var license = data.cardData && data.cardData.license;
        if (Array.isArray(license)) license = license[0];
        // "other" names no licence; for a gated dataset (CC3D and its variants: a
        // signed licence is required) say that instead.
        if (license === "other") license = null;
        var gated = data.gated && data.gated !== "false";
        setStat(card, "downloads", typeof data.downloadsAllTime === "number" ? shortNumber(data.downloadsAllTime) : null);
        setStat(card, "likes", typeof data.likes === "number" ? shortNumber(data.likes) : null);
        setStat(card, "license", license ? String(license).toUpperCase() : null);
        setStat(card, "gated", gated ? "Gated" : null);
        card.querySelector(".hf-card-stats").hidden = false;
      })
      .catch(function () {
        /* keep the static card */
      });
  }

  function init() {
    document.querySelectorAll("[data-hf-dataset]").forEach(load);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
