import { memo, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'
import { CopyButton } from './ui'

function CodeBlock({ className, children }: { className?: string; children?: ReactNode }) {
  const language = /language-(\w+)/.exec(className || '')?.[1] ?? 'text'
  const source = String(children ?? '').replace(/\n$/, '')
  return (
    <div className="code-block">
      <div className="code-head">
        <span className="code-lang">{language}</span>
        <CopyButton text={source} />
      </div>
      <pre><code className={className}>{children}</code></pre>
    </div>
  )
}

export const Markdown = memo(function Markdown({ content }: { content: string }) {
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[[rehypeHighlight, { detect: true, ignoreMissing: true }]]}
        components={{
          // `pre > code` becomes our card; inline code keeps the default styling.
          pre: ({ children }) => <>{children}</>,
          code({ className, children, ...props }) {
            const isBlock = /language-/.test(className || '') || String(children).includes('\n')
            if (!isBlock) return <code className={className} {...props}>{children}</code>
            return <CodeBlock className={className}>{children}</CodeBlock>
          },
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>
          ),
          table: ({ children }) => <div style={{ overflowX: 'auto' }}><table>{children}</table></div>,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
})
