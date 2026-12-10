"use client";

import { useState, type ReactNode } from "react";
import { User, Bot, RotateCcw } from "lucide-react";
import type { Message, Source } from "@/types";
import SourceCard from "./SourceCard";

interface Props {
  message: Message;
  isStreaming?: boolean;
  onRetry?: (prompt: string) => void;
}

function formatMs(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function renderInline(
  text: string,
  sources: Source[] | null | undefined,
  onCiteClick: (index: number) => void
): ReactNode[] {
  // Match fenced inline code (`...`), bold (**...**), or [Source: ...] citations
  const tokenRegex = /(`[^`]+`|\*\*[^*]+\*\*|\[Source:\s*[^\]]+\])/g;
  const parts = text.split(tokenRegex);

  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
      return (
        <code
          key={idx}
          className="px-1 py-0.5 rounded bg-background/70 border border-border/60 font-mono text-xs"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length >= 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("[Source:") && part.endsWith("]")) {
      const label = part.slice(8, -1).trim();
      const matchedIdx = (sources || []).findIndex((s) =>
        label.toLowerCase().includes(s.doc_name.toLowerCase())
      );
      return (
        <button
          key={idx}
          type="button"
          onClick={() => matchedIdx >= 0 && onCiteClick(matchedIdx)}
          className="inline-flex items-center px-1.5 py-0.5 mx-0.5 rounded bg-primary/10 text-primary hover:bg-primary/20 text-xs font-medium transition-colors"
          title={matchedIdx >= 0 ? `Jump to ${label}` : label}
        >
          {part}
        </button>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

function MarkdownContent({
  content,
  sources,
  onCiteClick,
  isStreaming,
}: {
  content: string;
  sources?: Source[] | null;
  onCiteClick: (index: number) => void;
  isStreaming?: boolean;
}) {
  const blocks = content.split(/(```[\s\S]*?```)/g);

  return (
    <div className={`text-sm space-y-2 leading-relaxed ${isStreaming ? "typing-cursor" : ""}`}>
      {blocks.map((block, bIdx) => {
        if (block.startsWith("```") && block.endsWith("```")) {
          const inner = block.slice(3, -3).replace(/^[a-zA-Z0-9_-]+\n/, "");
          return (
            <pre
              key={bIdx}
              className="p-3 rounded-lg bg-background/80 border border-border overflow-x-auto font-mono text-xs"
            >
              <code>{inner}</code>
            </pre>
          );
        }

        const lines = block.split("\n");
        const elements: ReactNode[] = [];
        let listItems: { ordered: boolean; items: string[] } | null = null;

        const flushList = (keyPrefix: string) => {
          if (!listItems) return;
          if (listItems.ordered) {
            elements.push(
              <ol key={keyPrefix} className="list-decimal pl-5 space-y-1">
                {listItems.items.map((item, i) => (
                  <li key={i}>{renderInline(item, sources, onCiteClick)}</li>
                ))}
              </ol>
            );
          } else {
            elements.push(
              <ul key={keyPrefix} className="list-disc pl-5 space-y-1">
                {listItems.items.map((item, i) => (
                  <li key={i}>{renderInline(item, sources, onCiteClick)}</li>
                ))}
              </ul>
            );
          }
          listItems = null;
        };

        lines.forEach((line, lIdx) => {
          const trimmed = line.trim();
          const ulMatch = /^[-*]\s+(.+)$/.exec(trimmed);
          const olMatch = /^\d+\.\s+(.+)$/.exec(trimmed);

          if (ulMatch) {
            if (listItems && listItems.ordered) flushList(`${bIdx}-${lIdx}-pre`);
            if (!listItems) listItems = { ordered: false, items: [] };
            listItems.items.push(ulMatch[1]);
            return;
          }
          if (olMatch) {
            if (listItems && !listItems.ordered) flushList(`${bIdx}-${lIdx}-pre`);
            if (!listItems) listItems = { ordered: true, items: [] };
            listItems.items.push(olMatch[1]);
            return;
          }

          flushList(`${bIdx}-${lIdx}-flush`);

          if (!trimmed) return;
          if (trimmed.startsWith("### ")) {
            elements.push(
              <h4 key={`${bIdx}-${lIdx}`} className="font-semibold text-sm pt-1">
                {renderInline(trimmed.slice(4), sources, onCiteClick)}
              </h4>
            );
          } else if (trimmed.startsWith("## ") || trimmed.startsWith("# ")) {
            const text = trimmed.replace(/^#+\s+/, "");
            elements.push(
              <h3 key={`${bIdx}-${lIdx}`} className="font-semibold text-base pt-1">
                {renderInline(text, sources, onCiteClick)}
              </h3>
            );
          } else {
            elements.push(
              <p key={`${bIdx}-${lIdx}`}>
                {renderInline(line, sources, onCiteClick)}
              </p>
            );
          }
        });

        flushList(`${bIdx}-end`);
        return <div key={bIdx} className="space-y-1.5">{elements}</div>;
      })}
    </div>
  );
}

export default function MessageBubble({ message, isStreaming, onRetry }: Props) {
  const isUser = message.role === "user";
  const [highlightedIdx, setHighlightedIdx] = useState<number | null>(null);

  return (
    <div className={`flex gap-3 ${isUser ? "justify-end" : ""}`}>
      {!isUser && (
        <div className="w-8 h-8 rounded-full bg-primary/10 flex items-center justify-center shrink-0">
          <Bot size={18} className="text-primary" />
        </div>
      )}
      <div className={`max-w-[75%] space-y-2 ${isUser ? "order-first" : ""}`}>
        <div
          className={`rounded-2xl px-4 py-2.5 ${
            isUser
              ? "bg-primary text-primary-foreground ml-auto"
              : message.isError
              ? "bg-red-500/10 border border-red-500/30"
              : "bg-muted"
          }`}
        >
          {isUser ? (
            <p className="text-sm whitespace-pre-wrap">{message.content}</p>
          ) : (
            <MarkdownContent
              content={message.content}
              sources={message.sources}
              onCiteClick={(idx) => setHighlightedIdx(idx)}
              isStreaming={isStreaming}
            />
          )}
        </div>
        {message.isError && message.retryPrompt && onRetry && (
          <button
            type="button"
            onClick={() => onRetry(message.retryPrompt!)}
            className="inline-flex items-center gap-1.5 text-xs text-primary hover:underline"
          >
            <RotateCcw size={12} />
            Retry
          </button>
        )}
        {message.sources && message.sources.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {message.sources.map((src, i) => (
              <SourceCard
                key={i}
                source={src}
                forceExpanded={highlightedIdx === i}
                highlighted={highlightedIdx === i}
              />
            ))}
          </div>
        )}
        {!isUser && !isStreaming && message.timings && (
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full border border-border bg-muted/50 text-[11px] text-muted-foreground">
            <span>Retrieval {formatMs(message.timings.retrieval_ms)}</span>
            <span>&middot;</span>
            <span>Rerank {formatMs(message.timings.rerank_ms)}</span>
            <span>&middot;</span>
            <span>LLM {formatMs(message.timings.llm_ms)}</span>
            <span>&middot;</span>
            <span>Retries: {message.timings.retries_used}</span>
          </div>
        )}
      </div>
      {isUser && (
        <div className="w-8 h-8 rounded-full bg-primary flex items-center justify-center shrink-0">
          <User size={18} className="text-primary-foreground" />
        </div>
      )}
    </div>
  );
}
