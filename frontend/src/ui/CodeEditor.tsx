import { javascript } from '@codemirror/lang-javascript'
import { python } from '@codemirror/lang-python'
import { indentUnit } from '@codemirror/language'
import { EditorState } from '@codemirror/state'
import { keymap } from '@codemirror/view'
import { indentWithTab } from '@codemirror/commands'
import { basicSetup, EditorView } from 'codemirror'
import { useEffect, useRef } from 'react'

const look = EditorView.theme({
  '&': { height: '100%', fontSize: '15px', backgroundColor: '#fff' },
  '&.cm-focused': { outline: '2px solid var(--biro)' },
  '.cm-scroller': { fontFamily: "ui-monospace, 'Cascadia Code', Consolas, monospace", lineHeight: '1.55' },
  '.cm-gutters': { backgroundColor: 'var(--desk)', border: 0, color: 'var(--pencil)' },
})

/** `value` is the starting text; later changes come from `onChange`. Remount with a new key to replace the text. */
export default function CodeEditor({ value, language, onChange, readOnly = false, label }: { value: string; language: 'python' | 'javascript'; onChange?: (v: string) => void; readOnly?: boolean; label: string }) {
  const host = useRef<HTMLDivElement>(null)
  const change = useRef(onChange)
  const start = useRef(value)
  useEffect(() => { change.current = onChange })
  useEffect(() => {
    const view = new EditorView({
      parent: host.current!,
      state: EditorState.create({
        doc: start.current,
        extensions: [basicSetup, keymap.of([indentWithTab]), look, indentUnit.of(language === 'python' ? '    ' : '  '), language === 'python' ? python() : javascript(),
          EditorState.readOnly.of(readOnly), EditorView.contentAttributes.of({ 'aria-label': label }), EditorView.updateListener.of((u) => { if (u.docChanged) change.current?.(u.state.doc.toString()) })],
      }),
    })
    return () => view.destroy()
  }, [language, readOnly, label])
  return <div ref={host} className="code" />
}
