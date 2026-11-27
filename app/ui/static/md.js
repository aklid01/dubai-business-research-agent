(function () {
  const esc = (s) =>
    String(s == null ? "" : s).replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );

  function inline(t, sources) {
    let s = esc(t);
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
    s = s.replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>',
    );
    s = s.replace(/\[(\d{1,3})\]/g, (m, n) => {
      const src = sources && sources[n - 1];
      if (src && /^https?:\/\//.test(src.url)) {
        return (
          '<a class="cite" href="' +
          esc(src.url) +
          '" title="' +
          esc(src.title || src.domain || "") +
          '" target="_blank" rel="noopener noreferrer">[' +
          n +
          "]</a>"
        );
      }
      return '<span class="cite orphan">[' + n + "]</span>";
    });
    return s;
  }

  const cells = (row) =>
    row
      .trim()
      .replace(/^\|/, "")
      .replace(/\|$/, "")
      .split("|")
      .map((c) => c.trim());
  const isBlock = (l) =>
    /^(#{1,6})\s/.test(l) ||
    /^\s*[-*+]\s+/.test(l) ||
    /^\s*\d+[.)]\s+/.test(l) ||
    /^\s*\|.*\|\s*$/.test(l);

  window.renderMarkdown = function (src, sources) {
    const lines = String(src || "")
      .replace(/\r/g, "")
      .split("\n");
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const l = lines[i];
      if (!l.trim()) {
        i++;
        continue;
      }
      let m = l.match(/^(#{1,6})\s+(.*)$/);
      if (m) {
        out.push("<h" + m[1].length + ">" + inline(m[2], sources) + "</h" + m[1].length + ">");
        i++;
        continue;
      }
      if (
        /^\s*\|.*\|\s*$/.test(l) &&
        i + 1 < lines.length &&
        /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])
      ) {
        const head = cells(l);
        i += 2;
        let h =
          "<table><thead><tr>" +
          head.map((c) => "<th>" + inline(c, sources) + "</th>").join("") +
          "</tr></thead><tbody>";
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
          h +=
            "<tr>" +
            cells(lines[i])
              .map((c) => "<td>" + inline(c, sources) + "</td>")
              .join("") +
            "</tr>";
          i++;
        }
        out.push(h + "</tbody></table>");
        continue;
      }
      if (/^\s*[-*+]\s+/.test(l)) {
        let h = "<ul>";
        while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
          h += "<li>" + inline(lines[i].replace(/^\s*[-*+]\s+/, ""), sources) + "</li>";
          i++;
        }
        out.push(h + "</ul>");
        continue;
      }
      if (/^\s*\d+[.)]\s+/.test(l)) {
        let h = "<ol>";
        while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
          h += "<li>" + inline(lines[i].replace(/^\s*\d+[.)]\s+/, ""), sources) + "</li>";
          i++;
        }
        out.push(h + "</ol>");
        continue;
      }
      const para = [];
      while (i < lines.length && lines[i].trim() && !isBlock(lines[i])) {
        para.push(lines[i].trim());
        i++;
      }
      if (!para.length) {
        para.push(l.trim());
        i++;
      }
      out.push("<p>" + inline(para.join(" "), sources) + "</p>");
    }
    return out.join("\n");
  };
})();
