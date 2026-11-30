/** The agent's types the chat uses (ADR-0071, ADR-0072), from the contracts. */

export type {
  AgentConversation,
  AgentConversationSummary,
  AgentErrorCode,
  AgentLimits,
  AgentProposal,
  AgentStatus,
  AgentToEditor,
  AgentToolRecord,
  AgentToView,
  ConversationStatus,
  EditorContext,
  ProposalStatus,
  ShownOnMap,
  TurnStatus,
  ViewContext,
} from '@floormesh/contracts'

/** A drawing uploaded with a message: its path in the draft and the floor it was dropped on. */
export interface AttachmentLike {
  path: string
  floor?: string | null
}
