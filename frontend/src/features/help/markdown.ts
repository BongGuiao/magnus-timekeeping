export type InlineNode =
  | { type: 'text'; text: string }
  | { type: 'strong'; children: InlineNode[] }
  | { type: 'em'; children: InlineNode[] }
  | { type: 'code'; text: string }

export type MarkdownBlock =
  | { type: 'heading'; level: number; text: string }
  | { type: 'paragraph'; text: string }
  | { type: 'list'; ordered: boolean; start: number; items: MarkdownBlock[][] }
  | { type: 'blockquote'; children: MarkdownBlock[] }
  | { type: 'table'; header: string[]; rows: string[][] }
  | { type: 'rule' }

const listItemPattern = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/
const tableSeparatorPattern = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/

function indentOf(line: string): number {
  return line.length - line.trimStart().length
}

function splitTableRow(line: string): string[] {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim())
}

/** Parses the Markdown subset used by the manuals into plain data (no raw HTML is ever produced). */
export function parseMarkdown(markdown: string): MarkdownBlock[] {
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n')
  const blocks: MarkdownBlock[] = []
  let index = 0

  while (index < lines.length) {
    const line = lines[index]
    const trimmed = line.trim()
    if (!trimmed) {
      index += 1
      continue
    }

    const heading = /^(#{1,6})\s+(.*?)\s*#*$/.exec(trimmed)
    if (heading) {
      blocks.push({ type: 'heading', level: heading[1].length, text: heading[2] })
      index += 1
      continue
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push({ type: 'rule' })
      index += 1
      continue
    }

    if (trimmed.startsWith('>')) {
      const quoted: string[] = []
      while (index < lines.length && lines[index].trim().startsWith('>')) {
        quoted.push(lines[index].trim().replace(/^>\s?/, ''))
        index += 1
      }
      blocks.push({ type: 'blockquote', children: parseMarkdown(quoted.join('\n')) })
      continue
    }

    if (trimmed.startsWith('|') && index + 1 < lines.length && tableSeparatorPattern.test(lines[index + 1])) {
      const header = splitTableRow(trimmed)
      const rows: string[][] = []
      index += 2
      while (index < lines.length && lines[index].trim().startsWith('|')) {
        rows.push(splitTableRow(lines[index]))
        index += 1
      }
      blocks.push({ type: 'table', header, rows })
      continue
    }

    const listMatch = listItemPattern.exec(line)
    if (listMatch) {
      const baseIndent = indentOf(line)
      const ordered = /\d/.test(listMatch[2])
      const items: MarkdownBlock[][] = []
      let itemLines: string[] | null = null
      const flush = () => {
        if (itemLines) items.push(parseMarkdown(itemLines.join('\n')))
      }
      while (index < lines.length) {
        const current = lines[index]
        const match = listItemPattern.exec(current)
        if (match && indentOf(current) === baseIndent && /\d/.test(match[2]) === ordered) {
          flush()
          itemLines = [match[3]]
          index += 1
          continue
        }
        if (!current.trim()) {
          // A blank line continues the list only if indented content or another item follows.
          let next = index + 1
          while (next < lines.length && !lines[next].trim()) next += 1
          const following = lines[next]
          const followingMatch = following === undefined ? null : listItemPattern.exec(following)
          const continues = following !== undefined && (
            indentOf(following) > baseIndent
            || (followingMatch !== null && indentOf(following) === baseIndent && /\d/.test(followingMatch[2]) === ordered)
          )
          if (!continues) break
          itemLines?.push('')
          index += 1
          continue
        }
        if (indentOf(current) > baseIndent) {
          itemLines?.push(current.slice(Math.min(indentOf(current), baseIndent + 4)))
          index += 1
          continue
        }
        break
      }
      flush()
      blocks.push({ type: 'list', ordered, start: ordered ? Number.parseInt(listMatch[2], 10) || 1 : 1, items })
      continue
    }

    const paragraph: string[] = []
    while (index < lines.length) {
      const current = lines[index]
      const currentTrimmed = current.trim()
      if (!currentTrimmed || /^#{1,6}\s/.test(currentTrimmed) || currentTrimmed.startsWith('>')
        || (paragraph.length > 0 && listItemPattern.test(current))) break
      paragraph.push(currentTrimmed)
      index += 1
    }
    blocks.push({ type: 'paragraph', text: paragraph.join(' ') })
  }

  return blocks
}

/** Parses **bold**, *italic* / _italic_ and `code` spans. */
export function parseInline(text: string): InlineNode[] {
  const nodes: InlineNode[] = []
  let buffer = ''
  let index = 0
  const pushText = () => {
    if (buffer) nodes.push({ type: 'text', text: buffer })
    buffer = ''
  }
  while (index < text.length) {
    const rest = text.slice(index)
    if (rest.startsWith('`')) {
      const end = text.indexOf('`', index + 1)
      if (end > index) {
        pushText()
        nodes.push({ type: 'code', text: text.slice(index + 1, end) })
        index = end + 1
        continue
      }
    }
    if (rest.startsWith('**') || rest.startsWith('__')) {
      const marker = rest.slice(0, 2)
      const end = text.indexOf(marker, index + 2)
      if (end > index + 2) {
        pushText()
        nodes.push({ type: 'strong', children: parseInline(text.slice(index + 2, end)) })
        index = end + 2
        continue
      }
    }
    if ((rest.startsWith('*') || rest.startsWith('_')) && !/\s/.test(rest.charAt(1))) {
      const marker = rest.charAt(0)
      const end = text.indexOf(marker, index + 1)
      const previous = text.charAt(index - 1)
      if (end > index + 1 && (marker === '*' || !/\w/.test(previous))) {
        pushText()
        nodes.push({ type: 'em', children: parseInline(text.slice(index + 1, end)) })
        index = end + 1
        continue
      }
    }
    buffer += text.charAt(index)
    index += 1
  }
  pushText()
  return nodes
}

export function stripInline(text: string): string {
  return text.replace(/[*_`]/g, '')
}
