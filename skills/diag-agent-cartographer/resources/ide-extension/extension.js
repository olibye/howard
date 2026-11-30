'use strict';

const fs = require('fs');
const path = require('path');

const URI_RE = /^(?:([a-zA-Z][a-zA-Z0-9+.-]*):)?(?:\/\/([^/?#]*))?([^?#]*)(?:\?([^#]*))?(?:#(.*))?$/;
const STARTUML_RE = /^\s*@startuml(?:\s+([A-Za-z0-9_.-]+))?\s*$/;
const ENDUML_RE = /^\s*@enduml\s*$/;
const META_ID_RE = /^\s*'\s*@id:\s*([A-Za-z0-9_.-]+)\s*$/;
const META_PARENT_RE = /^(\s*'\s*@parent:\s*)([^\s#]+(?:#[^\s]+)?)\s*$/;
const META_CHILD_RE = /^(\s*'\s*@child:\s*.+?\s*->\s*)([^\s#]+(?:#[^\s]+)?)\s*$/;
const FENCE_OPEN_RE = /^\s{0,3}(`{3,}|~{3,})(.*)$/;
const FENCE_CLOSE_RE = /^\s{0,3}(`{3,}|~{3,})\s*$/;
const INLINE_CODE_RE = /(`+)(.+?)\1/g;
const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.+?)(?:\s+#+\s*)?$/;
const LINE_ANCHOR_RE = /^L([1-9]\d*)(?:[-–]L?([1-9]\d*))?(?:C[1-9]\d*)?$/;
const BRACKET_LINK_RE = /\[\[([^\[\]\r\n]+?)\]\]/g;
const BRACKET_INNER_RE = /^([^\s{}\[\]]+)(?:\s*\{([^}]*)\}\s*(.*)|\s+(.*))?$/;

function safeDecode(value) {
  if (!value) {
    return '';
  }
  try {
    return decodeURIComponent(value);
  } catch (_) {
    return value;
  }
}

function parseUri(raw) {
  const m = URI_RE.exec(raw);
  if (!m) {
    return null;
  }
  const authority = m[2] || '';
  const hostPort = authority.includes('@') ? authority.slice(authority.lastIndexOf('@') + 1) : authority;
  const hostname = hostPort.replace(/:\d+$/, '').toLowerCase();
  return {
    scheme: m[1] ? m[1].toLowerCase() : '',
    authority,
    hostname,
    path: m[3] || '',
    query: m[4] || '',
    fragment: typeof m[5] === 'string' ? m[5] : null,
  };
}

function classifyTarget(rawTarget) {
  if (!rawTarget || typeof rawTarget !== 'string') {
    return 'ignore';
  }
  const trimmed = rawTarget.trim();
  if (!trimmed) {
    return 'ignore';
  }
  if (/^[A-Za-z]:[\\/]/.test(trimmed)) {
    return 'internal';
  }
  const parsed = parseUri(trimmed);
  if (!parsed || !parsed.scheme) {
    return 'internal';
  }
  if (parsed.scheme === 'vscode-resource' || parsed.scheme === 'vscode-webview-resource') {
    return 'cdn';
  }
  if (parsed.scheme === 'http' || parsed.scheme === 'https') {
    if (parsed.hostname === 'vscode-cdn.net' || parsed.hostname.endsWith('.vscode-cdn.net')) {
      return 'cdn';
    }
    return 'external';
  }
  return 'external';
}

function isInterceptableTarget(rawTarget) {
  const kind = classifyTarget(rawTarget);
  return kind === 'internal' || kind === 'cdn';
}

function blankInlineCode(line) {
  return line.replace(/(`+)([^`\r\n]*?)\1/g, (match) => ' '.repeat(match.length));
}

function parseBufferLinks(text, languageId) {
  const isMarkdown = languageId === 'markdown';
  const lines = String(text || '').split(/\r?\n/);
  const links = [];

  let inFence = false;
  let fenceChar = '';
  let fenceLen = 0;
  let inDiagram = false;

  for (let lineIdx = 0; lineIdx < lines.length; lineIdx++) {
    const rawLine = lines[lineIdx];

    if (isMarkdown) {
      if (inFence) {
        const closeMatch = FENCE_CLOSE_RE.exec(rawLine);
        if (closeMatch && closeMatch[1][0] === fenceChar && closeMatch[1].length >= fenceLen) {
          inFence = false;
          fenceChar = '';
          fenceLen = 0;
        }
      } else {
        const openMatch = FENCE_OPEN_RE.exec(rawLine);
        if (openMatch && !(openMatch[1][0] === '`' && openMatch[2].includes('`'))) {
          inFence = true;
          fenceChar = openMatch[1][0];
          fenceLen = openMatch[1].length;
        }
      }
    }

    if (STARTUML_RE.test(rawLine)) {
      inDiagram = true;
    }

    const parentMatch = META_PARENT_RE.exec(rawLine);
    if (parentMatch) {
      const target = parentMatch[2];
      if (isInterceptableTarget(target)) {
        const startCol = parentMatch[1].length;
        links.push({
          kind: 'parent',
          target,
          tooltip: null,
          label: null,
          line: lineIdx,
          startCol,
          endCol: startCol + target.length,
        });
      }
    } else {
      const childMatch = META_CHILD_RE.exec(rawLine);
      if (childMatch) {
        const target = childMatch[2];
        if (isInterceptableTarget(target)) {
          const startCol = childMatch[1].length;
          links.push({
            kind: 'child',
            target,
            tooltip: null,
            label: null,
            line: lineIdx,
            startCol,
            endCol: startCol + target.length,
          });
        }
      }
    }

    const scanLine = isMarkdown && !inFence && !inDiagram ? blankInlineCode(rawLine) : rawLine;
    BRACKET_LINK_RE.lastIndex = 0;
    let m;
    while ((m = BRACKET_LINK_RE.exec(scanLine)) !== null) {
      const innerSlice = rawLine.slice(m.index + 2, m.index + 2 + m[1].length);
      const leadWs = /^\s*/.exec(innerSlice)[0].length;
      const trimmedInner = innerSlice.slice(leadWs).trimEnd();
      const parsedInner = BRACKET_INNER_RE.exec(trimmedInner);
      if (!parsedInner) {
        continue;
      }
      const target = parsedInner[1];
      if (!isInterceptableTarget(target)) {
        continue;
      }
      const rawTooltip = parsedInner[2];
      const rawLabel = parsedInner[3] !== undefined ? parsedInner[3] : parsedInner[4];
      const tooltip = typeof rawTooltip === 'string' && rawTooltip.length > 0 ? rawTooltip : null;
      const label = typeof rawLabel === 'string' && rawLabel.length > 0 ? rawLabel : null;
      const startCol = m.index + 2 + leadWs;
      links.push({
        kind: 'hyperlink',
        target,
        tooltip,
        label,
        line: lineIdx,
        startCol,
        endCol: startCol + target.length,
      });
    }

    if (ENDUML_RE.test(rawLine)) {
      inDiagram = false;
    }
  }

  return links;
}

function stripMarkdownOutsideCode(segment) {
  return segment
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/<[^>]+>/g, '');
}

function slugifyHeading(rawHeading) {
  const parts = [];
  let lastIdx = 0;
  INLINE_CODE_RE.lastIndex = 0;
  let m;
  while ((m = INLINE_CODE_RE.exec(rawHeading)) !== null) {
    parts.push(stripMarkdownOutsideCode(rawHeading.slice(lastIdx, m.index)));
    parts.push(m[2]);
    lastIdx = m.index + m[0].length;
  }
  parts.push(stripMarkdownOutsideCode(rawHeading.slice(lastIdx)));

  const cleaned = parts.join('').trim().toLowerCase();
  const exact = cleaned
    .replace(/\s+/g, '-')
    .replace(/[^\p{L}\p{M}\p{N}_-]/gu, '')
    .replace(/^-+|-+$/g, '');
  const collapsed = exact.replace(/-+/g, '-');
  return { exact, collapsed };
}

function resolveAnchorLineInText(content, rawAnchor, options) {
  if (!rawAnchor) {
    return 1;
  }
  const diagramOnly = Boolean(options && options.diagramOnly);
  const anchor = safeDecode(rawAnchor);
  const lines = String(content || '').split(/\r?\n/);

  // 1. Resolve exact PlantUML diagram IDs (@startuml <id> or ' @id: <id>).
  let currentStartLine = null;
  let currentHeaderId = null;
  let currentMetaId = null;
  const diagramHeaderLines = new Map();
  const diagramPrimaryLines = new Map();

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const startMatch = STARTUML_RE.exec(line);
    if (startMatch) {
      if (currentStartLine !== null) {
        const primary = currentMetaId || currentHeaderId;
        if (primary && !diagramPrimaryLines.has(primary)) {
          diagramPrimaryLines.set(primary, currentStartLine);
        }
        if (currentHeaderId && !diagramHeaderLines.has(currentHeaderId)) {
          diagramHeaderLines.set(currentHeaderId, currentStartLine);
        }
      }
      currentStartLine = i + 1;
      currentHeaderId = startMatch[1] || null;
      currentMetaId = null;
      continue;
    }

    const idMatch = META_ID_RE.exec(line);
    if (idMatch) {
      if (currentStartLine !== null) {
        currentMetaId = idMatch[1];
      } else if (!diagramPrimaryLines.has(idMatch[1])) {
        diagramPrimaryLines.set(idMatch[1], i + 1);
      }
      continue;
    }

    if (ENDUML_RE.test(line) && currentStartLine !== null) {
      const primary = currentMetaId || currentHeaderId;
      if (primary && !diagramPrimaryLines.has(primary)) {
        diagramPrimaryLines.set(primary, currentStartLine);
      }
      if (currentHeaderId && !diagramHeaderLines.has(currentHeaderId)) {
        diagramHeaderLines.set(currentHeaderId, currentStartLine);
      }
      currentStartLine = null;
      currentHeaderId = null;
      currentMetaId = null;
    }
  }

  if (currentStartLine !== null) {
    const primary = currentMetaId || currentHeaderId;
    if (primary && !diagramPrimaryLines.has(primary)) {
      diagramPrimaryLines.set(primary, currentStartLine);
    }
    if (currentHeaderId && !diagramHeaderLines.has(currentHeaderId)) {
      diagramHeaderLines.set(currentHeaderId, currentStartLine);
    }
  }

  if (diagramPrimaryLines.has(anchor)) {
    return diagramPrimaryLines.get(anchor);
  }
  if (diagramHeaderLines.has(anchor)) {
    return diagramHeaderLines.get(anchor);
  }
  if (diagramOnly) {
    return 1;
  }

  // 2. Resolve Markdown heading slugs (outside fenced code blocks) and HTML id/name anchors.
  const lowerAnchor = anchor.toLowerCase();
  const exactCounts = new Map();
  const collapsedCounts = new Map();
  let collapsedFallbackLine = null;
  let htmlAnchorLine = null;
  let inFence = false;
  let fenceChar = '';
  let fenceLen = 0;

  const escapedAnchor = anchor.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const htmlIdRe = new RegExp(`\\b(?:id|name)\\s*=\\s*["']${escapedAnchor}["']`, 'i');

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (inFence) {
      const closeMatch = FENCE_CLOSE_RE.exec(line);
      if (closeMatch && closeMatch[1][0] === fenceChar && closeMatch[1].length >= fenceLen) {
        inFence = false;
        fenceChar = '';
        fenceLen = 0;
      }
      continue;
    }
    const openMatch = FENCE_OPEN_RE.exec(line);
    if (openMatch && !(openMatch[1][0] === '`' && openMatch[2].includes('`'))) {
      inFence = true;
      fenceChar = openMatch[1][0];
      fenceLen = openMatch[1].length;
      continue;
    }

    const headingMatch = HEADING_RE.exec(line);
    if (headingMatch) {
      const { exact, collapsed } = slugifyHeading(headingMatch[2]);
      if (exact) {
        const count = exactCounts.get(exact) || 0;
        exactCounts.set(exact, count + 1);
        const candidateExact = count === 0 ? exact : `${exact}-${count}`;
        if (candidateExact === lowerAnchor) {
          return i + 1;
        }
      }
      if (collapsed && collapsedFallbackLine === null) {
        const cCount = collapsedCounts.get(collapsed) || 0;
        collapsedCounts.set(collapsed, cCount + 1);
        const candidateCollapsed = cCount === 0 ? collapsed : `${collapsed}-${cCount}`;
        if (candidateCollapsed === lowerAnchor) {
          collapsedFallbackLine = i + 1;
        }
      }
    }

    if (htmlAnchorLine === null && htmlIdRe.test(line)) {
      htmlAnchorLine = i + 1;
    }
  }

  if (collapsedFallbackLine !== null) {
    return collapsedFallbackLine;
  }
  if (htmlAnchorLine !== null) {
    return htmlAnchorLine;
  }

  // 3. Fall back to explicit uppercase #L<line> anchors.
  const lineMatch = LINE_ANCHOR_RE.exec(rawAnchor);
  if (lineMatch) {
    return parseInt(lineMatch[1], 10);
  }
  return 1;
}

function cdnUriToFsPath(parsed) {
  let decoded = safeDecode(parsed.path || '');
  if (/^\/file\/\/+/i.test(decoded) || /^\/file\/+(?=[A-Za-z]:)/i.test(decoded)) {
    decoded = '/' + decoded.replace(/^\/file\/+/i, '');
  } else {
    decoded = decoded.replace(/^\/+/, '/');
  }
  if (process.platform === 'win32' && /^\/[A-Za-z]:/.test(decoded)) {
    decoded = decoded.slice(1);
  }
  return path.normalize(decoded);
}

function extractSourceBase(sourceUriOrPath) {
  if (!sourceUriOrPath) {
    return null;
  }
  if (typeof sourceUriOrPath === 'object') {
    if (typeof sourceUriOrPath.baseDir === 'string' && sourceUriOrPath.baseDir) {
      return {
        baseDir: path.resolve(sourceUriOrPath.baseDir),
        filePath: sourceUriOrPath.filePath ? path.resolve(sourceUriOrPath.filePath) : null,
      };
    }
    if (typeof sourceUriOrPath.scheme === 'string') {
      const scheme = sourceUriOrPath.scheme.toLowerCase();
      if (scheme === 'file') {
        if (typeof sourceUriOrPath.fsPath === 'string' && sourceUriOrPath.fsPath) {
          const fsPath = path.resolve(sourceUriOrPath.fsPath);
          return { baseDir: path.dirname(fsPath), filePath: fsPath };
        }
        return null;
      }
      const rawUriStr = typeof sourceUriOrPath.toString === 'function' ? sourceUriOrPath.toString() : '';
      if (rawUriStr && classifyTarget(rawUriStr) === 'cdn') {
        const parsedCdn = parseUri(rawUriStr);
        if (parsedCdn && parsedCdn.path) {
          const fsPath = cdnUriToFsPath(parsedCdn);
          return { baseDir: path.dirname(fsPath), filePath: fsPath };
        }
      }
      return null;
    }
    if (typeof sourceUriOrPath.fsPath === 'string' && sourceUriOrPath.fsPath) {
      const fsPath = path.resolve(sourceUriOrPath.fsPath);
      return { baseDir: path.dirname(fsPath), filePath: fsPath };
    }
    return null;
  }

  if (typeof sourceUriOrPath !== 'string') {
    return null;
  }
  const trimmed = sourceUriOrPath.trim();
  if (!trimmed) {
    return null;
  }
  if (/^[A-Za-z]:[\\/]/.test(trimmed)) {
    const norm = path.normalize(trimmed);
    return { baseDir: path.dirname(norm), filePath: norm };
  }

  const schemeMatch = /^([a-zA-Z][a-zA-Z0-9+.-]*):/.exec(trimmed);
  if (schemeMatch) {
    const scheme = schemeMatch[1].toLowerCase();
    if (scheme === 'file') {
      const parsed = parseUri(trimmed);
      if (!parsed || !parsed.path) {
        return null;
      }
      let decoded = safeDecode(parsed.path);
      if (process.platform === 'win32' && /^\/[A-Za-z]:/.test(decoded)) {
        decoded = decoded.slice(1);
      }
      const fsPath = path.normalize(decoded);
      return { baseDir: path.dirname(fsPath), filePath: fsPath };
    }
    if (classifyTarget(trimmed) === 'cdn') {
      const parsed = parseUri(trimmed);
      if (!parsed || !parsed.path) {
        return null;
      }
      const fsPath = cdnUriToFsPath(parsed);
      return { baseDir: path.dirname(fsPath), filePath: fsPath };
    }
    return null;
  }

  const resolved = path.resolve(trimmed);
  return { baseDir: path.dirname(resolved), filePath: resolved };
}

function extractSourceFsPath(sourceUriOrPath) {
  const base = extractSourceBase(sourceUriOrPath);
  return base ? base.filePath || base.baseDir : null;
}

function getWorkspaceBase(vscode) {
  const folders = vscode && vscode.workspace && vscode.workspace.workspaceFolders;
  if (Array.isArray(folders)) {
    for (let i = 0; i < folders.length; i++) {
      const folder = folders[i];
      if (folder && folder.uri && folder.uri.scheme === 'file' && folder.uri.fsPath) {
        return { baseDir: path.resolve(folder.uri.fsPath), filePath: null };
      }
    }
  }
  return null;
}

function resolveLinkTarget(rawTarget, sourceUriOrPath, options) {
  const kind = classifyTarget(rawTarget);
  if (kind !== 'internal' && kind !== 'cdn') {
    return null;
  }

  const trimmed = rawTarget.trim();
  const sourceBase = extractSourceBase(sourceUriOrPath);
  let filePath = null;
  let anchor = null;

  if (kind === 'cdn') {
    const parsed = parseUri(trimmed);
    if (!parsed || !parsed.path) {
      return null;
    }
    filePath = cdnUriToFsPath(parsed);
    anchor = parsed.fragment || null;
  } else {
    const hashIdx = trimmed.indexOf('#');
    const rawPathPart = hashIdx >= 0 ? trimmed.slice(0, hashIdx) : trimmed;
    anchor = hashIdx >= 0 && hashIdx < trimmed.length - 1 ? trimmed.slice(hashIdx + 1) : null;
    const decodedPath = safeDecode(rawPathPart);

    if (!decodedPath) {
      if (!sourceBase || !sourceBase.filePath) {
        return null;
      }
      filePath = sourceBase.filePath;
    } else if (path.isAbsolute(decodedPath)) {
      filePath = path.normalize(decodedPath);
    } else {
      if (!sourceBase || !sourceBase.baseDir) {
        return null;
      }
      filePath = path.resolve(sourceBase.baseDir, decodedPath);
    }
  }

  let line = 1;
  if (anchor) {
    let resolvedFromFile = false;
    try {
      if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
        const content = fs.readFileSync(filePath, 'utf8');
        line = resolveAnchorLineInText(content, anchor, options);
        resolvedFromFile = true;
      }
    } catch (_) {
      resolvedFromFile = false;
    }
    if (!resolvedFromFile && !(options && options.diagramOnly)) {
      const directLine = LINE_ANCHOR_RE.exec(anchor);
      if (directLine) {
        line = parseInt(directLine[1], 10);
      }
    }
  }

  return {
    filePath,
    line,
    anchor,
  };
}

function createDocumentLinkProvider(vscode) {
  return {
    provideDocumentLinks(document) {
      if (!document || !document.uri) {
        return [];
      }
      const docBase =
        document.uri.scheme === 'file' && document.uri.fsPath
          ? { baseDir: path.dirname(path.resolve(document.uri.fsPath)), filePath: path.resolve(document.uri.fsPath) }
          : null;
      const sourceBase = docBase || getWorkspaceBase(vscode);
      if (!sourceBase) {
        return [];
      }

      const parsedLinks = parseBufferLinks(document.getText(), document.languageId);
      return parsedLinks.map((entry) => {
        const range = new vscode.Range(
          new vscode.Position(entry.line, entry.startCol),
          new vscode.Position(entry.line, entry.endCol)
        );
        const docLink = new vscode.DocumentLink(range);
        docLink.tooltip = entry.tooltip || `Open ${entry.target}`;
        docLink._bmadTarget = entry.target;
        docLink._bmadSource = sourceBase;
        docLink._bmadKind = entry.kind;
        return docLink;
      });
    },

    resolveDocumentLink(link) {
      if (!link || !link._bmadTarget) {
        return link;
      }
      const diagramOnly = link._bmadKind === 'parent' || link._bmadKind === 'child';
      const resolved = resolveLinkTarget(link._bmadTarget, link._bmadSource, { diagramOnly });
      if (!resolved) {
        return link;
      }
      link.target = vscode.Uri.file(resolved.filePath).with({
        fragment: `L${resolved.line}`,
      });
      link.resolved = resolved;
      return link;
    },
  };
}

function createOpenTargetHandler(vscode) {
  return async function openTarget(arg, sourceArg) {
    let rawTarget = null;
    let sourceCandidate = sourceArg;
    let linkKind = null;

    if (arg && typeof arg === 'object' && typeof arg.target === 'string') {
      rawTarget = arg.target;
      sourceCandidate = arg.sourceUri || arg.source || sourceArg;
      linkKind = arg.kind || null;
    } else if (typeof arg === 'string') {
      rawTarget = arg;
    }

    let sourceBase = extractSourceBase(sourceCandidate);
    if (!sourceBase && vscode.window && vscode.window.activeTextEditor && vscode.window.activeTextEditor.document) {
      const editorUri = vscode.window.activeTextEditor.document.uri;
      if (editorUri && editorUri.scheme === 'file' && editorUri.fsPath) {
        sourceBase = extractSourceBase(editorUri);
      }
    }
    if (!sourceBase) {
      sourceBase = getWorkspaceBase(vscode);
    }

    const diagramOnly = linkKind === 'parent' || linkKind === 'child';
    const resolved = resolveLinkTarget(rawTarget, sourceBase, { diagramOnly });
    if (!resolved) {
      return null;
    }

    const fileUri = vscode.Uri.file(resolved.filePath);
    const doc = await vscode.workspace.openTextDocument(fileUri);
    const maxZeroLine = typeof doc.lineCount === 'number' && doc.lineCount > 0 ? doc.lineCount - 1 : resolved.line - 1;
    const zeroLine = Math.min(Math.max(0, resolved.line - 1), Math.max(0, maxZeroLine));
    const pos = new vscode.Position(zeroLine, 0);
    const selection = new vscode.Range(pos, pos);

    const editor = await vscode.window.showTextDocument(doc, {
      selection,
      preview: false,
    });
    if (editor && typeof editor.revealRange === 'function' && vscode.TextEditorRevealType) {
      editor.revealRange(selection, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
    }

    return resolved;
  };
}

function activate(context, injectedVscode) {
  const vscode = injectedVscode || require('vscode');
  const provider = createDocumentLinkProvider(vscode);
  const openTargetHandler = createOpenTargetHandler(vscode);

  const cmdDisposable = vscode.commands.registerCommand('bmadDiag.openTarget', openTargetHandler);
  const linkDisposable = vscode.languages.registerDocumentLinkProvider(
    [{ language: 'markdown' }, { language: 'plantuml' }],
    provider
  );

  if (context && Array.isArray(context.subscriptions)) {
    context.subscriptions.push(cmdDisposable, linkDisposable);
  }

  return {
    provider,
    openTarget: openTargetHandler,
  };
}

function deactivate() {}

module.exports = {
  activate,
  deactivate,
  classifyTarget,
  isInterceptableTarget,
  parseBufferLinks,
  slugifyHeading,
  resolveAnchorLineInText,
  extractSourceBase,
  extractSourceFsPath,
  resolveLinkTarget,
  createDocumentLinkProvider,
  createOpenTargetHandler,
};
