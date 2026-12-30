import { ArrowRight, ScanSearch } from 'lucide-react'
import { fitQuestion, operationLabel } from './api'
import { cls, CopyButton } from './ui'
import type { Plan, Studio } from './types'

interface Props {
  plan: Plan
  studio: Studio
  adopt?: (value: Plan) => void
  revise?: (question: string) => void
}

/** Display the guest review separately from the user's active plan. */
export function FitReview({ plan, studio, adopt, revise }: Props) {
  const review = plan.fit_review ?? (plan.mode === 'claim' ? plan : undefined)
  if (!review) return null
  const alt = review !== plan
  const ready = review.status === 'ready'
  const claim = review.claim
  if (!alt && !claim) return null
  const test = studio.catalog.find((p) => p.id === (review.probe_id ?? claim?.probe_id))
  const question = fitQuestion(review)
  return (
    <aside className={cls('fit-box', alt && !ready && 'warning')}>
      <h3>
        <ScanSearch aria-hidden="true" />
        {alt
          ? ready
            ? 'Claim check suggests a different plan'
            : 'Claim check would hold back'
          : 'What this test measures'}
      </h3>
      {alt && <p>{review.explanation}</p>}
      {alt && ready && test && (
        <>
          <strong>
            {test.package} · {operationLabel(test.id, review.params, test.label)}
          </strong>
          <div className="proposal-params">
            {Object.entries(review.params).map(([key, value]) => (
              <code key={key}>
                {key}={String(value)}
              </code>
            ))}
            <code>reported={review.reported_version ?? 'unknown'}</code>
          </div>
        </>
      )}
      {claim && (
        <>
          {!alt && <p>{claim.measures}</p>}
          <p>{claim.excludes}</p>
          {claim.excerpt && !plan.evidence.includes(claim.excerpt) && (
            <blockquote>{claim.excerpt}</blockquote>
          )}
          {!!claim.cues?.length && (
            <p>
              <b>Model cues</b> · {claim.cues.join(', ')}. The offline comparison flagged a possible mismatch.
            </p>
          )}
        </>
      )}
      {alt && (
        <>
          {!ready && question && (
            <p>
              <b>{question}</b>
            </p>
          )}
          <p>
            <small>Experimental second opinion. Your original proposal is unchanged.</small>
          </p>
          {(adopt || revise) && (
            <div className="fit-actions">
              {ready && adopt && (
                <button className="btn" onClick={() => adopt(review)}>
                  Review this alternative <ArrowRight />
                </button>
              )}
              {!ready && question && <CopyButton text={question} label="Copy follow-up question" />}
              {revise && (
                <button className="link-btn" onClick={() => revise(question ?? review.explanation)}>
                  Revise report <ArrowRight />
                </button>
              )}
            </div>
          )}
        </>
      )}
    </aside>
  )
}
