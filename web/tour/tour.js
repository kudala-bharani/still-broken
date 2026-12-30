// The model runs here. The release evidence always comes from build_tour.py.
;(() => {
  const $ = (id) => document.getElementById(id)
  const all = (selector) => Array.from(document.querySelectorAll(selector))
  const data = JSON.parse($('payload').textContent)
  const { measurements, model, presets, labels, validation, consequences, walkthrough } = data
  const create = (tag, text, cls) => {
    const node = document.createElement(tag)
    if (text != null) node.textContent = text
    if (cls) node.className = cls
    return node
  }
  function save(name, value, type = 'application/json') {
    const url = URL.createObjectURL(
      new Blob([typeof value === 'string' ? value : JSON.stringify(value, null, 2)], { type }),
    )
    const a = create('a')
    a.href = url
    a.download = name
    document.body.append(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1500)
  }
  function show(title, children, style = '') {
    const dialog = $('dialog')
    $('dialogTitle').textContent = title
    $('contents').replaceChildren(...children)
    dialog.className = style
    dialog.showModal()
    $('close').focus()
  }
  $('close').onclick = () => $('dialog').close()
  $('enlarge').onclick = () =>
    show('Local workbench', [$('enlarge').querySelector('img').cloneNode()], 'large')
  $('credits').onclick = () => show('Font, model and test licenses', [$('licenses').content.cloneNode(true)])

  // This section deliberately separates captured MLX planning from the live in-page classifier below.
  const lab = data.repository
  const exercises = [
    'An overnight shift lasts four hours. After a 15-minute break, 225 minutes should be billable.',
    'A 30-minute shift crosses midnight. The original calculation subtracts two clock readings on the same day.',
    '75 minutes is 1:15. Both versions fail this assertion. Check the requested value before changing the code.',
    'The planner asks for a concrete example. Nothing ran.',
  ]
  function renderLab(which) {
    const liveCase = which === 4,
      item = liveCase ? lab.featured : lab.rows[which],
      has = Boolean(item.receipt)
    all('[data-lab]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.lab) === which)))
    $('lab-issue').textContent = liveCase
      ? item.title
      : which === 0
        ? item.report.body
        : item.report.title + '. ' + item.report.body.split('\n')[0]
    $('lab-origin').textContent =
      (item.usage.calls ? 'Qwen3 4B' : 'Literal parser') +
      (liveCase ? ' · marshmallow · v2' : has ? ' · clock.py:' + item.at.line : ' · More detail needed')
    $('lab-spec').textContent = has ? item.call : item.question
    $('lab-expected').hidden = !has
    $('lab-outcomes').hidden = !has
    $('lab-inspect').hidden = !has
    $('lab-receipt').hidden = !has
    $('lab-verdict').textContent = liveCase
      ? 'The upstream test checked this input and expectation. All five approaches succeeded on this case.'
      : exercises[which]
    const attribution = $('lab-credit')
    if (liveCase) {
      const link = (title, url) => {
        const a = create('a', title)
        a.href = url
        a.rel = 'noopener noreferrer'
        a.target = '_blank'
        return a
      }
      attribution.replaceChildren(
        link('Original issue', item.url),
        ' · ',
        link('Merged fix', item.merge),
        '.',
      )
    } else attribution.textContent = 'Original Shiftlog fixture.'
    $('lab-trace').onclick = () => {
      const trace = create('ol', null, 'lab-steps')
      if (liveCase) {
        for (const line of [
          'The first proposal selected OneOf.options with empty choices and an extra label. The expected list was empty.',
          'Two AI reviewers accepted the input and expectation before execution.',
          'The test failed on ' +
            item.revisions[0].slice(0, 10) +
            ' and passed on ' +
            item.revisions[1].slice(0, 10) +
            '.',
          'An independent AI reviewer found the same input and expectation in the upstream test.',
        ])
          trace.append(create('li', line))
      } else for (const event of item.events) trace.append(create('li', event.detail))
      const summary = create(
        'p',
        item.usage.calls
          ? item.usage.calls +
              ' local model call' +
              (item.usage.calls === 1 ? '' : 's') +
              ' · ' +
              item.usage.input_tokens.toLocaleString() +
              ' input tokens · ' +
              item.usage.output_tokens +
              ' output tokens'
          : 'The report already contained a complete, unambiguous assertion. No model call was needed.',
      )
      const nodes = [summary, trace]
      if (has)
        nodes.push(
          create(
            'p',
            item.probes + ' separate macOS workers checked the call and replayed the exported test.',
          ),
        )
      show('How this check was planned', nodes)
    }
    if (!has) return
    $('lab-expected').textContent = 'Expected ' + item.expected
    item.outputs.forEach((out, i) => {
      const state = item.receipt.snapshots[i]
      const result = $(i ? 'lab-after' : 'lab-before')
      result.textContent = out
      result.parentElement.className = state.test === 'pass' ? 'lab-good' : 'lab-bad'
      $(i ? 'lab-last' : 'lab-first').textContent =
        (state.test === 'pass' ? 'Test passed' : 'Test failed') + ' · 2/2 agree'
    })
    $('lab-inspect').onclick = () => {
      const button = create('button', 'Save test ↓', 'text-btn')
      button.id = 'lab-download'
      button.onclick = () => save(item.test.filename, item.test.source, 'text/x-python')
      show('Verified regression test', [
        create(
          'p',
          'Run in a trusted environment with the intended ' +
            (liveCase ? 'marshmallow' : 'shiftlog') +
            ' package installed. Both recorded snapshots ran this exact test.',
        ),
        create('pre', item.test.source),
        button,
      ])
    }
    $('lab-receipt').onclick = () =>
      save(
        (liveCase ? 'marshmallow-2869-' : 'shiftlog-') + item.receipt.sha256.slice(0, 10) + '.json',
        item.receipt,
      )
  }
  all('[data-lab]').forEach((b) => (b.onclick = () => renderLab(Number(b.dataset.lab))))
  renderLab(4)
  function selectCohort(key) {
    const panel = lab.groups[key],
      tools = panel.arms,
      main = tools.workbench,
      prior = tools.v3 ? 3 : tools.v2 ? 2 : tools.v1 ? 1 : 0,
      followup = prior > 0
    all('[data-cohort]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.cohort === key)))
    $('lab-question').textContent = followup
      ? 'Predicted tests and visible symptoms'
      : key === 'A'
        ? 'Relevant, repeatable checks'
        : 'Relevant checks that detected a change'
    $('lab-arms').replaceChildren()
    const chart = create('table')
    const body = create('tbody')
    if (followup) {
      chart.setAttribute('aria-label', 'First proposals across ' + panel.n + ' reports')
      const head = create('thead')
      const headings = create('tr')
      for (const label of ['Approach', 'Proposed', 'Symptom', 'Fail → pass']) {
        const th = create('th', label)
        th.scope = 'col'
        headings.append(th)
      }
      head.append(headings)
      chart.append(head, body)
      $('lab-arms').append(chart)
    }
    for (const [a, name] of [
      ['workbench', 'Still Broken? v' + (prior + 1)],
      ...(followup ? [['v' + prior, 'Still Broken? v' + prior]] : []),
      ['literal', followup ? 'Rules v' + (prior + 1) : 'Literal parser'],
      ['mini', 'mini-SWE-agent'],
      ['aider', 'Aider'],
    ]) {
      if (followup) {
        const tr = create('tr')
        const nameCell = create('th', name)
        nameCell.scope = 'row'
        tr.append(nameCell)
        for (const key of ['proposed', 'visible', 'primary']) {
          const count = tools[a][key]
          const td = create('td')
          const track = create('span', null, 'lab-meter')
          track.setAttribute('aria-hidden', 'true')
          const fill = create('i')
          fill.style.width = (100 * count) / panel.n + '%'
          track.append(fill)
          td.append(key === 'primary' ? create('strong', count + ' / ' + panel.n) : String(count), track)
          tr.append(td)
        }
        body.append(tr)
        continue
      }
      const n = tools[a].primary,
        row = create('div'),
        track = create('div')
      const bar = create('div')
      bar.style.width = (100 * n) / panel.n + '%'
      track.append(bar)
      row.append(create('span', name), track, create('strong', n + ' / ' + panel.n))
      $('lab-arms').append(row)
    }
    $('lab-sample').textContent = {
      A: 'The latest 12 unseen reports from each of six projects. Questions, feature requests and reports about older versions stayed in the sample.',
      B: 'Ten other issues in the same projects with a linked change and a regression assertion. The check must distinguish the two versions.',
      C: 'A separate test on ten more projects, using the same linked-fix rules. The small samples make it hard to draw broad conclusions.',
      D: 'We revised the agent after studying misses. This stricter trial used examples in eleven new projects. It awards credit only to a supported test predicted before execution.',
      E: 'This selected group contains other issues whose reporters specified an example and the expected behavior. It cannot estimate general coverage.',
      G: 'The fourth planner saw 16 new reports from ten projects. Each gave an input and an expected transformation. Eight were from projects in earlier samples. This narrow group cannot estimate general coverage.',
      F: 'The third planner saw 32 examples in 20 new projects. Each had a small input, a stated goal, a linked fix and a regression test. Eight indexes reached a size limit. All cases count.',
    }[key]
    $('lab-funnel').textContent =
      'Still Broken? proposed ' +
      main.proposed +
      ' checks. ' +
      main.stable +
      ' ran consistently. ' +
      (followup
        ? main.relevant_change +
          ' relevant checks detected a change. ' +
          main.primary +
          ' predicted tests failed before the fix and passed after it. Both AI reviewers had to support each prediction.'
        : key === 'A'
          ? 'Both AI reviewers saw the reported symptom in ' + main.visible + ' of ' + panel.n + ' issues.'
          : main.red_green +
            ' of ' +
            panel.n +
            ' met the stricter test of predicting the expected output, then verifying a fail followed by a pass.')
    $('lab-export').onclick = () =>
      save('still-broken-group-' + key + '.json', {
        group: key,
        protocol: lab.plans[key] ?? lab.protocol,
        ...panel,
      })
  }
  all('[data-cohort]').forEach((b) => (b.onclick = () => selectCohort(b.dataset.cohort)))
  selectCohort('G')

  // Kept separate from the original seven studies. The same issue can be
  // unseen to one planner and a development example for a later version.
  const draftContext = {
    G: 'The original sixteen reports with explicit examples. Fixing the reader gave us a second chance at these known failures.',
    H: 'A separate search for linked fixes. These cases informed the next revision of the reader.',
    I: 'A wider search that required an upstream test. Two approved checks needed installed package metadata.',
    J: 'An independent replication that exposed errors in reports containing several examples. Case J01 shows why matching a call to its own result matters.',
    K: 'This search traced closed issues to their fixes. We used the earlier misses to teach the reader to follow a second call and check the direction of a correction.',
    L: 'This sample targeted packages whose current metadata declared no required dependencies in the test environment. Older revisions may still need setup.',
    M: 'The initial broad search stopped after a request for commit details failed. One report qualified before that stop. We excluded every visited project from N.',
    O: 'Every project here was absent from the earlier rosters. We froze the reader before screening any of these issues. The package metadata filter and requirement for a clear intended result narrow the sample.',
    N: 'One solved issue per project. In a later review of the reports alone, two AI readers agreed that 16 had inputs and a testable requirement. Only three of those also fit a simple call. Nine of the ten proposed calls failed during import.',
  }
  const scopeNames = {
    value: 'Full value',
    exception: 'Exception',
    list: 'Materialized list',
    terminal: 'Method result',
    property: 'One property',
    display: 'Displayed lines only',
    'non-null': 'Non-None only',
  }
  const matchNames = {
    same: 'Same example',
    narrower: 'Narrower assertion',
    related: 'Related example',
    unclear: 'Unclear match',
  }
  function describeRuns(card) {
    if (!card.reasons) return ''
    const captions = {
      import: 'the package failed to import',
      unsupported: 'the worker could not record the returned value',
      probe: 'the call could not finish',
      unavailable: 'the call was unavailable',
      disagreement: 'the two runs disagreed',
      other: 'the result was inconclusive',
    }
    const [before, after] = card.reasons
    if (before === after) return ' On both revisions, ' + captions[before] + '.'
    return (
      (before ? ' Before the change, ' + captions[before] + '.' : '') +
      (after ? ' After the change, ' + captions[after] + '.' : '')
    )
  }
  function reasonFor(card) {
    const r = card.decision
    if (card.draft) return 'Verified · ' + scopeNames[card.draft.scope] + '.'
    if (r.status === 'source_error') return 'Source unavailable within the study limits.'
    if (r.status !== 'ok')
      return 'No scored prediction. Planning status was ' + r.status.replaceAll('_', ' ') + '.'
    if (!r.proposal) return 'No supported operation was proposed.'
    if (r.votes.some((v) => v[0] !== 'yes')) return 'The reviewers did not both endorse this operation.'
    if (r.scope === 'open') return 'The planner proposed a call but left the expected result open.'
    if (r.votes.some((v) => v[1] !== 'yes')) return 'The reviewers did not both endorse this expectation.'
    if (r.verdict === 'inconclusive')
      return card.reasons
        ? 'Both reviewers supported the proposed test.'
        : 'The reviewers supported the proposed test. Its standalone replay was inconclusive.'
    return 'The test did not show a failure on the original and a pass on the fix.'
  }
  const stageLabels = {
    full: 'Verified full result',
    narrow: 'Verified narrow check',
    no_call: 'No call proposed',
    call_disputed: 'Call disputed',
    no_answer: 'No expected result',
    answer_disputed: 'Expected result disputed',
    import: 'Import failed',
    unsupported: 'Unsupported return type',
    probe: 'Call could not finish',
    unavailable: 'Call unavailable',
    disagreement: 'Inconsistent runs',
    other: 'Inconclusive',
    multiple: 'Several execution problems',
    replay: 'Test replay incomplete',
    no_fail_pass: 'No fail → pass',
    source_error: 'Source unavailable',
    late: 'Time limit reached',
    step_limit: 'Call limit reached',
    model_error: 'Model failed',
    invalid: 'Invalid proposal',
    error: 'Planning failed',
    withheld: 'Withheld',
  }
  function compareReaders(card) {
    const pair = data.drafting[card.case[0]].model_pair
    const { decision, without_model: control, stages } = card
    const same = decision.artifact && decision.artifact === control.artifact
    const changed = pair.gained.includes(card.case) ? 'with' : pair.lost.includes(card.case) ? 'without' : ''
    const signal = changed
      ? 'Verified only ' + changed + ' the model'
      : card.draft
        ? same
          ? 'Same verified file'
          : 'Both verified'
        : 'Neither verified'
    $('model-difference').textContent = '· ' + signal
    const detail = {
      O16: 'The same expression appeared twice, first with the bug and then with the desired result. Rules alone left the answer open. With Qwen3, the reader followed “instead should be” to False. The first upstream assertion checks exactly this case.',
      O03: 'The issue gave two version strings and said leading space should be ignored. Both modes produced the same equality check.',
      G01: 'The report used a loop over four numbers. Rules alone asked for an example. Qwen3 chose the first number, then the reader paired it with the corresponding Portuguese phrase.',
      G02: 'The report mapped zero to the Turkish word above the call. The reader could pair them directly. It produced the same file without the model.',
    }[card.case]
    $('model-example-detail').textContent = detail || ''
    $('model-example-detail').hidden = !detail
    $('mode-outcomes').replaceChildren(
      ...[decision, control].map((row, i) => {
        const side = create('div')
        const duration = row.ms >= 1000 ? (row.ms / 1000).toFixed(2) + ' s' : row.ms + ' ms'
        const turns = row.turns + ' model ' + (row.turns === 1 ? 'call' : 'calls')
        side.dataset.stage = stages[i]
        side.append(
          create('dt', i ? 'Model off' : 'Model enabled'),
          create('dd', stageLabels[stages[i]]),
          create(
            'dd',
            ['source_error', 'withheld'].includes(row.status) ? 'No attempt' : turns + ' · ' + duration,
          ),
        )
        return side
      }),
    )
    const shared = data.drafting[card.case[0]].summary.success - pair.wins
    $('mode-replay').textContent =
      'In group ' +
      card.case[0] +
      ', ' +
      pair.wins +
      ' verified only with the model, ' +
      pair.losses +
      ' only without it, ' +
      shared +
      ' with both and ' +
      (pair.ties - shared) +
      ' with neither.'
    const links = []
    for (const [ids, mode] of [
      [pair.gained, 'on'],
      [pair.lost, 'off'],
    ]) {
      const next = ids.find((id) => id !== card.case)
      if (!next) continue
      const link = create(
        'a',
        (mode === 'on' ? 'Only with the model' : 'Only without the model') + ' · ' + next + ' →',
        'text-btn',
      )
      link.href = '#case-' + next
      link.onclick = activateCaseLink
      links.push(link)
    }
    if (card.case === 'G01' || card.case === 'O16') {
      const id = card.case === 'O16' ? 'O03' : 'G02'
      const control = create('a', 'Same test without AI · ' + id + ' →', 'text-btn')
      control.href = '#case-' + id
      control.onclick = activateCaseLink
      links.unshift(control)
    }
    $('mode-examples').replaceChildren(...links)
    $('mode-examples').hidden = !links.length
  }
  function caseLink(id, replay) {
    const link = $('draft-anchor')
    link.href = '#case-' + id + (replay ? '-assisted' : '')
    link.textContent = 'Link to ' + id + (replay ? ' replay' : '')
  }
  function renderAssisted(card, replay) {
    caseLink(card.case, replay)
    const record = card.followup
    const { first, assisted } = record
    const attempt = replay ? assisted : first
    const label = replay ? 'assisted' : 'first'
    const same = assisted.test.sha256 === first.test.sha256
    const earlier = assisted.base !== first.base
    $('assist-first').setAttribute('aria-pressed', String(!replay))
    $('assist-replay').setAttribute('aria-pressed', String(replay))
    $('draft-assisted').dataset.stage = label
    $('assist-state').textContent = replay
      ? (same ? 'Same test' : 'Rewritten test') + ' · excluded from score'
      : 'Draft approved · execution inconclusive'
    $('assist-call').textContent = attempt.call
    $('assist-base').textContent = replay
      ? earlier
        ? 'Earlier revision · failed'
        : 'Before · failed'
      : 'Original run'
    $('assist-before').textContent = replay ? attempt.before : 'Package import failed'
    $('assist-target').textContent = replay ? 'After · passed' : 'Predicted answer'
    $('assist-after').textContent = attempt.expected
    $('assist-detail').textContent = replay
      ? record.detail
      : 'Both AI reviewers accepted the proposed test. The original setup could not run it reliably. Select the assisted replay to see what changed.'
    $('assist-refs').textContent = 'Revisions ' + attempt.base.slice(0, 8) + ' → ' + record.merge.slice(0, 8)
    $('assist-first').onclick = () => renderAssisted(card, false)
    $('assist-replay').onclick = () => renderAssisted(card, true)
    $('assist-inspect').onclick = () => {
      const nodes = [
        create('p', card.issue + ' · ' + $('assist-state').textContent),
        create('pre', attempt.test.source),
        create('p', 'SHA-256 · ' + attempt.test.sha256),
        create(
          'p',
          'Inspect the package and test before running. The assisted replay requires the local cache on the original Mac.',
        ),
      ]
      if (replay)
        nodes.push(
          create(
            'pre',
            `"$(sh './Launch Still Broken.command' --python)" -IBS scripts/replay_assisted.py ` +
              card.case +
              ' --open',
          ),
        )
      show(card.case + (replay ? ' · Assisted replay' : ' · First attempt'), nodes)
    }
    $('assist-test').onclick = () => save(attempt.test.filename, attempt.test.source, 'text/x-python')
    $('assist-receipt').onclick = () => save(card.case + '-' + label + '-receipt.json', attempt.receipt)
  }
  function renderPrediction(card, replay = false) {
    const { draft, comparison } = card
    $('draft-example').textContent = card.title || card.issue
    $('draft-explain').textContent = card.followup
      ? card.followup.title
      : reasonFor(card) + describeRuns(card) + (card.explanation ? ' ' + card.explanation : '')
    compareReaders(card)
    $('draft-original').hidden = !card.original
    $('draft-origin').textContent = card.original?.explanation || ''
    $('draft-assisted').hidden = !card.followup
    if (card.followup) renderAssisted(card, replay)
    else caseLink(card.case, false)
    $('draft-report').href = card.url
    $('draft-upstream').hidden = $('draft-proof').hidden = !draft
    if (!draft) return
    $('draft-call').textContent = draft.call
    $('draft-was').textContent = draft.before
    $('draft-want').textContent = draft.expected
    $('draft-note').replaceChildren(
      create('strong', matchNames[comparison.relation] + ' · '),
      comparison.summary,
    )
    $('draft-upstream').href =
      'https://github.com/' +
      draft.repo +
      '/blob/' +
      draft.merge +
      '/' +
      comparison.path.split('/').map(encodeURIComponent).join('/') +
      '#L' +
      comparison.line
    $('draft-inspect').onclick = () => {
      const code = create('pre', draft.test.source)
      show(card.case + ' · Generated unittest', [
        create('p', card.issue + ' · ' + scopeNames[draft.scope]),
        code,
        create('p', 'SHA-256 · ' + draft.test.sha256),
        create(
          'p',
          'Review this file and its package before execution. The recorded run used macOS with both source snapshots pinned.',
        ),
        create(
          'pre',
          `"$(sh './Launch Still Broken.command' --python)" -IBS scripts/replay_prediction.py ` +
            card.case +
            ' --open',
        ),
        create(
          'p',
          'Run this command from the project folder. Add --fetch to allow downloading missing GitHub sources. The test still requires your approval.',
        ),
      ])
    }
    $('draft-test').onclick = () => save(draft.test.filename, draft.test.source, 'text/x-python')
    $('draft-receipt').onclick = () => save(card.case + '-receipt.json', draft.receipt)
  }
  const countNoun = (n, noun) => n + ' ' + noun + (n === 1 ? '' : 's')
  function selectPrediction(key, selected, replay = false) {
    const group = data.drafting[key],
      scores = group.summary,
      n = group.reports
    all('[data-prediction]').forEach((b) =>
      b.setAttribute('aria-pressed', String(b.dataset.prediction === key)),
    )
    $('draft-phase').textContent =
      (group.phase === 'unseen'
        ? 'Unseen'
        : group.phase === 'secondary'
          ? 'Secondary analysis'
          : 'Development replay') +
      ' · ' +
      countNoun(group.projects, 'project')
    $('draft-headline').textContent =
      n === 1
        ? scores.success
          ? 'The single report yielded a verified test'
          : 'The single report yielded no verified test'
        : scores.success + ' of ' + n + ' reports yielded a verified test'
    $('draft-context').textContent = draftContext[key]
    const rows = [
      ['Original v4', group.original],
      ...(group.paired ? [['Previous v8', group.paired.success]] : []),
      ...(group.previous ? [['Reviewed v9', group.previous.success]] : []),
      ['Without model', group.literal],
      [group.version + ' + model', scores.success],
    ]
    $('draft-rows').replaceChildren(
      ...rows.map(([name, total]) => {
        const row = create('div'),
          track = create('div'),
          bar = create('div')
        bar.style.width = (100 * total) / n + '%'
        track.append(bar)
        row.append(create('span', name), track, create('strong', total + ' / ' + n))
        return row
      }),
    )
    const narrow = scores.success - scores.direct_or_exception
    $('draft-metrics').textContent =
      group.version +
      ' proposed ' +
      countNoun(scores.proposed, 'call') +
      ' and ' +
      countNoun(scores.with_expectation, 'expectation') +
      '. Reviewers endorsed ' +
      countNoun(scores.both_accept_test, 'test') +
      '. ' +
      (scores.success
        ? 'Of the verified tests, ' +
          scores.direct_or_exception +
          ' checked a selected value or exception and ' +
          narrow +
          ' checked a narrower property.'
        : 'No test met all the verification requirements.')
    $('draft-first').textContent = group.first
      ? 'First unseen run · ' +
        group.first.version +
        ' verified ' +
        group.first.success +
        ' of ' +
        n +
        (key === 'N'
          ? '. We locked v10 during collection, before seeing the selected reports.'
          : '. The ' + group.version + ' result uses those same reports for development.')
      : key === 'G'
        ? 'These reports helped shape the reader. Choose an unseen sample to check how well the changes transferred.'
        : 'First attempts only. An unavailable source, an ambiguous result or an inconclusive run still counts in the denominator.'
    if (group.selection.shortfall) {
      $('draft-first').textContent +=
        ' We selected ' +
        countNoun(n, 'eligible report') +
        ' against a target of ' +
        group.selection.target +
        '.'
    }
    $('draft-export').onclick = () => save('still-broken-predictions-' + key + '.json', group)
    const menu = $('draft-choice')
    menu.replaceChildren(
      ...group.cards.map((card) => {
        const option = create(
          'option',
          card.case + ' · ' + card.issue + (card.draft ? ' · verified' : card.followup ? ' · assisted' : ''),
        )
        option.value = card.case
        return option
      }),
    )
    const first =
      selected ||
      group.cards.find((c) => c.case === 'G02') ||
      group.cards.find((c) => c.draft) ||
      group.cards[0]
    menu.value = first.case
    menu.onchange = () => renderPrediction(group.cards[menu.selectedIndex])
    renderPrediction(first, replay)
  }
  for (const [key, group] of Object.entries(data.drafting)) {
    const btn = create(
      'button',
      key + ' · ' + (group.phase === 'unseen' ? 'Unseen' : group.phase === 'secondary' ? 'Secondary' : 'Dev'),
    )
    btn.append(create('span', group.summary.success + '/' + group.reports))
    btn.dataset.prediction = key
    btn.onclick = () => selectPrediction(key)
    $('draft-groups').append(btn)
  }
  // Only match existing public IDs. A fragment can change the selection,
  // never a URL, an export, or a test file in the underlying record.
  function openCaseLink() {
    const match = /^#case-([A-Z]\d{2})(-assisted)?$/.exec(location.hash)
    if (!match) return
    const [, id, stage] = match
    const card = data.drafting[id[0]]?.cards.find((c) => c.case === id)
    if (!card || (stage && !card.followup)) return
    selectPrediction(id[0], card, Boolean(stage))
    if (id === 'G01' || id === 'O16') $('draft-model').open = true
    const compact = matchMedia('(max-width: 880px)').matches
    $(compact ? 'draft-choice' : 'draft-groups').scrollIntoView({ block: 'start' })
    $('draft-choice').focus({ preventScroll: true })
  }
  selectPrediction('G')
  window.addEventListener('hashchange', openCaseLink)
  window.addEventListener('load', () => document.fonts.ready.then(openCaseLink), { once: true })
  $('draft-anchor').onclick = activateCaseLink
  $('model-example').onclick = activateCaseLink
  function activateCaseLink(event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    // A delayed hashchange could overwrite the next menu choice. Commit this
    // selection synchronously. Back/forward navigation still uses hashchange.
    const hash = event.currentTarget.hash
    if (hash !== location.hash) {
      try {
        history.pushState(null, '', hash)
      } catch {
        return // Keep native anchor navigation where local history is restricted.
      }
    }
    event.preventDefault()
    openCaseLink()
  }
  $('draft-diagnosis').onclick = () => {
    selectPrediction(
      'G',
      data.drafting.G.cards.find((c) => c.case === 'G15'),
      true,
    )
    $('assist-replay').focus({ preventScroll: true })
    $('draft-card').scrollIntoView({ block: 'start' })
  }

  let scope = 'both',
    version = '1.8.0',
    checkId = 'update-list'
  function selected() {
    const group = measurements[scope]
    return { ...group.evidence, ...group.targets[$('target').value] }
  }
  function currentCheck() {
    const row = selected().matrix.releases.find((r) => r.version === version)
    return row.checks.find((c) => c.id === checkId)
  }
  function inspect() {
    const check = currentCheck()
    $('details-label').textContent = check.label + ' · ' + version
    $('actual').replaceChildren(
      create('code', check.observed, check.status),
      create('span', 'Expected ' + check.expected),
    )
    for (const button of all('[data-check]')) {
      button.setAttribute('aria-pressed', String(button.dataset.check === version + '/' + checkId))
    }
  }
  function replay() {
    const { decision, matrix } = selected()
    for (const button of all('[data-scope]'))
      button.setAttribute('aria-pressed', String(button.dataset.scope === scope))
    $('recommendation').textContent = decision.heading
    $('recommendation').parentElement.classList.toggle('limited', !decision.candidate)
    let note = '1.8.0 still fails on updates. The next pass, 1.9.0, was withdrawn.'
    if (scope === 'filter') note = 'Filtering already works on 1.8.0. This check says nothing about updates.'
    else if (!decision.candidate)
      note = '1.9.0 was withdrawn. Both later passes require Python 3.11 or newer.'
    $('reason').textContent = note
    const head = create('thead'),
      body = create('tbody'),
      titles = create('tr')
    head.append(titles)
    const initial = create('th', 'Check')
    initial.scope = 'col'
    titles.append(initial)
    for (const r of matrix.releases) {
      const tag = decision.candidate === r.version ? 'Try first' : r.yanked ? 'Yanked' : ''
      const th = create('th')
      th.scope = 'col'
      const el = create('span', r.version)
      th.append(el, create('small', tag, r.yanked ? 'excluded' : 'qualified'))
      titles.append(th)
    }
    for (const check of matrix.releases[0].checks.filter((c) => c.kind === 'symptom')) {
      const tr = create('tr')
      const label = create('th', check.label.replace(' a ', ' '))
      label.scope = 'row'
      tr.append(label)
      for (const row of matrix.releases) {
        const item = row.checks.find((c) => c.id === check.id)
        const td = create('td'),
          button = create('button', undefined, item.status)
        button.dataset.check = row.version + '/' + check.id
        button.title = item.observed
        button.setAttribute('aria-label', item.label + ', ' + row.version + ', ' + item.status)
        const icon = create('span', item.status === 'pass' ? '✓' : '×')
        icon.setAttribute('aria-hidden', 'true')
        button.append(icon, create('span', item.status === 'pass' ? 'Pass' : 'Fail'))
        button.onclick = () => {
          version = row.version
          checkId = check.id
          inspect()
        }
        td.append(button)
        tr.append(td)
      }
      body.append(tr)
    }
    $('matrix').replaceChildren(head, body)
    if (!currentCheck()) checkId = matrix.releases[0].checks[0].id
    inspect()
    $('runtime').textContent = 'Ran on Python ' + matrix.python + '. Target filters metadata only.'
  }
  for (const button of all('[data-scope]'))
    button.onclick = () => {
      scope = button.dataset.scope
      replay()
    }
  $('target').onchange = replay
  $('save').onclick = () => save('still-broken-evidence.json', selected())
  $('inspect').onclick = () => {
    const check = currentCheck()
    const { matrix, test } = selected()
    const row = matrix.releases.find((r) => r.version === version)
    const passed = row.checks.filter((c) => c.kind === 'control' && c.status === 'pass').length
    const source = create('a', 'Release on PyPI ↗', 'text-btn')
    source.href = row.url
    source.target = '_blank'
    source.rel = 'noreferrer'
    const file = create('button', 'Python test ↓', 'text-btn')
    file.onclick = () => save('test_jsonpath.py', test, 'text/x-python')
    const links = create('div', null, 'flex')
    links.append(source, file)
    show(check.label + ' · ' + version, [
      create('p', 'Expected ' + check.expected),
      create('p', 'Observed ' + check.observed, check.status),
      create('pre', check.code.trim()),
      create(
        'p',
        passed +
          ' passing dictionary control' +
          (passed === 1 ? '' : 's') +
          ' on this release. Each check ran ' +
          matrix.repeats +
          ' times.',
      ),
      links,
    ])
  }
  replay()

  const report = $('report')
  const original = presets['click-linked']
  const linked = () => report.value === walkthrough.combined
  const { matrix, decision, draft, test } = walkthrough.evidence
  const reply = $('reply')
  const checks = matrix.releases[0].checks
  const option = '--' + matrix.params.name
  $('reported-release').textContent = decision.reported
  $('declaration').textContent = walkthrough.declaration
  $('issue-link').href = walkthrough.report_url
  $('context-link').href = walkthrough.linked_url
  $('proposal').append(
    'With no argument, ',
    create('code', option),
    ' should print the ' + matrix.params.kind + ' flag value ',
    create('code', checks[0].expected),
    '. The other two calls check that normal usage still works.',
  )
  for (const check of checks) {
    const line = create('div', null, 'flex')
    const name = create('span', check.label)
    name.append(create('small', check.kind === 'control' ? 'Control' : 'Reported failure'))
    line.append(name, create('code', check.expected))
    $('checks').append(line)
  }
  const saveTest = () => save('test_click.py', test, 'text/x-python')
  $('view-test').onclick = () => {
    const file = create('button', 'Download test ↓', 'text-btn')
    file.onclick = saveTest
    show('Click reproduction test', [
      create('p', 'Run this unittest file with one of the tested Click versions installed.'),
      create('pre', test.trim()),
      file,
    ])
  }

  // Reveal only measured outputs. Never interpolate pasted text or edits into a test or evidence file.
  function prepareResults() {
    const table = $('click-results')
    const header = table.createTHead().insertRow()
    for (const title of ['Click', option, 'Omitted', 'With ' + checks[2].expected]) {
      const th = create('th', title)
      th.scope = 'col'
      header.append(th)
    }
    const body = table.createTBody()
    for (const release of matrix.releases) {
      const row = body.insertRow()
      const label = create('th', release.version)
      label.scope = 'row'
      if (release.version === decision.candidate) label.append(create('small', 'Try first', 'pass'))
      if (release.version === decision.reported) label.append(create('small', 'Reported'))
      row.append(label)
      for (const check of release.checks) {
        const cell = row.insertCell()
        const passed = check.status === 'pass'
        const item = create('span', null, check.status)
        const mark = create('span', passed ? '✓ ' : '× ')
        mark.setAttribute('aria-hidden', 'true')
        item.append(
          mark,
          create('span', passed ? 'Passed, ' : 'Failed, ', 'sr'),
          passed ? check.observed : 'Error',
        )
        cell.append(item)
      }
    }
    const reported = matrix.releases.find((row) => row.version === decision.reported)
    $('reported-error').append(
      create('strong', reported.version + ' · '),
      create('code', reported.checks[0].observed),
    )
    $('controls-note').textContent =
      'Both controls passed on every release. Each check ran ' +
      matrix.repeats +
      ' times. ' +
      decision.candidate +
      ' was the first eligible pass after ' +
      decision.last_failure +
      '.'
    reply.value = draft
  }
  function fitDraft() {
    if (!reply.clientWidth || reply.value !== draft) return
    reply.style.height = 'auto'
    reply.style.height = reply.scrollHeight + reply.offsetHeight - reply.clientHeight + 'px'
  }
  window.addEventListener('resize', fitDraft)
  $('save-click-test').onclick = saveTest
  $('save-click').onclick = () => save('click-evidence.json', walkthrough.evidence)
  $('save-reply').onclick = () => save('click-reply.txt', reply.value, 'text/plain')
  $('reset-reply').onclick = () => {
    reply.value = draft
    fitDraft()
    reply.focus()
  }
  function step(results) {
    $('recording').hidden = !results
    $('review-plan').hidden = results
    $('review-actions').hidden = results
    $('step-source').textContent = results
      ? 'Recorded on Python ' + matrix.python
      : 'Recorded plan · ' + walkthrough.engine
    $('step-title').textContent = results ? decision.heading : 'Review the test'
    $('remove').textContent = results ? 'Back to plan' : 'Remove #3130'
  }
  function openStep(results) {
    if (!linked()) return
    step(results)
    if (results) fitDraft()
    $('step-title').focus({ preventScroll: true })
    const panel = $('walkthrough')
    panel.scrollIntoView({ block: panel.offsetHeight > window.innerHeight - 40 ? 'start' : 'nearest' })
  }
  $('preview-link').onclick = () =>
    show('Linked issue #3130', [
      create(
        'p',
        'This summary is included in the file. Adding it changes the text sent to the in-browser classifier.',
      ),
      create('pre', walkthrough.linked),
    ])
  $('include').onclick = () => {
    if (report.value === original) {
      report.value = walkthrough.combined
      rank()
      report.scrollTop = report.scrollHeight
    }
    openStep(false)
  }
  $('remove').onclick = () => {
    if (!$('recording').hidden) return openStep(false)
    report.value = original
    rank()
    $('include').focus({ preventScroll: true })
    $('include').scrollIntoView({ block: 'center' })
  }
  $('reveal').onclick = () => openStep(true)
  prepareResults()

  const nameOf = (id) => labels[id] ?? id
  $('model-meta').textContent =
    model.version +
    ' · ' +
    model.documents.length +
    ' authored examples · ' +
    model.labels.length +
    ' labels. This preview shows the raw ranking before the full planner checks for conflicting evidence.'
  function rank() {
    const value = report.value
    // A single character change invalidates this recorded plan, even if the top label stays the same.
    const withContext = linked()
    $('context-actions').hidden = value !== original && !withContext
    $('include').setAttribute('aria-expanded', String(withContext))
    $('include').textContent = withContext ? 'Review plan ↓' : 'Add linked context #3130'
    $('walkthrough').hidden = !withContext
    step(false)
    $('chars').textContent = value.length.toLocaleString('en-US') + ' / 4,000'
    for (const b of all('[data-case]'))
      b.setAttribute(
        'aria-pressed',
        String(value === presets[b.dataset.case] || (withContext && b.dataset.case === 'click-linked')),
      )
    const result = rankReport(model, value)
    const top = result[0]
    $('bars').replaceChildren()
    const box = $('insight')
    box.replaceChildren()
    if (!top || top.score < 1e-9) {
      $('bars').append(create('p', 'No matching terms yet.'))
      $('insight').textContent =
        'Try a short description of a Python package, the operation and the unexpected result.'
      return
    }
    for (const match of result.slice(0, 3)) {
      const line = create('div', null, 'match'),
        header = create('div', null, 'flex')
      header.append(create('span', nameOf(match.probe_id)), create('b', match.score.toFixed(3)))
      const bar = create('div', null, 'track'),
        meter = create('div')
      meter.style.width = Math.max(0, (100 * match.score) / top.score) + '%'
      bar.append(meter)
      line.append(header, bar)
      $('bars').append(line)
    }
    if (value === presets['known-miss']) {
      box.append(
        create('b', 'This is a false match. '),
        'The suggested test counts items. It cannot detect whether a particular item appears too rarely.',
      )
    } else if (value === original) {
      box.append(create('b', 'Recorded question for Click #3185'), create('p', walkthrough.question))
    } else if (withContext) {
      box.append(
        create('b', 'Linked context added'),
        create('p', 'Issue #3130 supplies the missing option and expected output.'),
      )
    } else if (top.excerpt) {
      box.append(create('b', 'Strongest passage'), create('blockquote', top.excerpt))
    } else box.textContent = 'Include an input and the output you expected for a more informative match.'
  }
  for (const b of all('[data-case]'))
    b.onclick = () => {
      report.value = presets[b.dataset.case]
      rank()
    }
  report.addEventListener('input', rank)
  report.value = original
  rank()

  const { challenge } = data
  const methods = {
    claim: 'Claim check',
    ablation: 'Without pair model',
    guard: 'Evidence check',
    local: 'Local classifier',
    rules: 'Keyword rules',
  }
  function setButtons(name, key) {
    for (const b of all('[data-' + name + ']'))
      b.setAttribute('aria-pressed', String(b.dataset[name] === key))
  }
  function planStudy(fresh) {
    $('challenge').setAttribute('aria-pressed', String(fresh))
    $('earlier').setAttribute('aria-pressed', String(!fresh))
    $('challenge-example').hidden = !fresh
    $('earlier-example').hidden = fresh
    $('evaluation-summary').textContent = fresh
      ? 'Only 30 of 90 new synthetic reports had a supported test. A proposal had to get the operation, inputs and reported release right. The product still requires review.'
      : 'Of 60 earlier reports, 20 had a supported test. The other 40 needed clarification or fell outside the library. Scores from the two studies are not directly comparable.'
    const other = fresh ? challenge.experiment.other : 40
    $('score-key').textContent =
      'Select a method. Red counts show how often it proposed a test on the ' +
      other +
      ' reports where it should have held back.'
    $('ship-note').textContent = fresh
      ? 'Claim check missed two targets. It found the right operation on 23 of 30 supported reports and made five false proposals. I required at least 24 and at most three.'
      : 'All three methods exceeded the limit of two false proposals. Each proposal still needs review.'
    function method(key) {
      setButtons('method', key)
      $('method').textContent = methods[key]
      if (fresh) {
        const row = challenge.consequences[key]
        $('hazard').replaceChildren(
          create('strong', row.mismatched + ' of ' + row.upgrades),
          'upgrade suggestions came from a mismatched plan. I ran the ' +
            challenge.records.length +
            ' distinct proposals on real releases to check the consequences.',
        )
      } else {
        const row = consequences.modes[key]
        $('hazard').replaceChildren(
          create('strong', row.unsupported_upgrades + row.clarify_upgrades + ' of ' + row.upgrades),
          'upgrade suggestions came from reports that needed clarification or fell outside the test library. ' +
            (row.altered_upgrades
              ? 'One more named the expected version while testing the wrong input.'
              : 'This replay assumes a reviewer accepted every proposal.'),
        )
      }
    }
    $('scores').replaceChildren()
    for (const [key, name] of Object.entries(methods)) {
      const row = fresh ? challenge.experiment.modes[key] : validation.splits.eval.modes[key]
      if (!row) continue
      const b = create('button')
      b.dataset.method = key
      const label = create('span', name)
      label.append(
        create(
          'small',
          (row.exact ?? row.exact_plans) + ' of ' + (row.proposed ?? row.ready) + ' proposals exact',
        ),
      )
      const misses = create('span', (row.false ?? row.false_ready) + ' / ' + other)
      misses.title = 'False proposals'
      const percent = create('strong', (100 * (row.precision ?? row.plan_precision)).toFixed(1) + '%')
      b.append(label, misses, percent)
      b.onclick = () => method(key)
      $('scores').append(b)
    }
    method(fresh ? 'claim' : 'guard')
    $('dataset').textContent = fresh
      ? 'Download 90 scored cases and replay results ↓'
      : 'Download 60 scored cases ↓'
    $('dataset').onclick = () =>
      fresh ? save('claim-challenge.json', challenge) : save('validation.json', validation)
  }
  function showCase(caught) {
    const sample = challenge.cases.find((r) => r.id === (caught ? 'b044' : 'b006'))
    $('prevented').setAttribute('aria-pressed', String(caught))
    $('missed').setAttribute('aria-pressed', String(!caught))
    $('case-heading').textContent = caught
      ? 'The dictionary already works'
      : 'The report leaves the type open'
    $('case-quote').textContent = sample.text
    $('case-reason').textContent = caught
      ? 'The error occurs when saving to JSON. The test only builds a dictionary. The pair model caught this one extra false proposal by asking a question. The expected label was outside scope.'
      : 'Every planner assumed an explicit boolean type. That assumption can change the result. The live editor now asks for the original declaration.'
    $('try-case').onclick = () => {
      report.value = sample.text
      rank()
      report.focus({ preventScroll: true })
      $('model').scrollIntoView()
    }
  }
  $('challenge').onclick = () => planStudy(true)
  $('earlier').onclick = () => planStudy(false)
  $('prevented').onclick = () => showCase(true)
  $('missed').onclick = () => showCase(false)
  $('audit').onclick = () => save('consequences.json', consequences)
  planStudy(true)
  showCase(true)

  const exercise = data.exercise
  const comparison = exercise.reports.find((r) => r.id === 'p18')
  $('pair-a').textContent = comparison.clear
  $('pair-b').textContent = comparison.ambiguous
  $('expression').textContent = exercise.expression
  const answers = ['neither', 'a', 'b', 'both']
  const correct = answers[Number(exercise.detects[0]) + 2 * Number(exercise.detects[1])]
  for (const button of all('[data-guess]')) {
    button.onclick = () => {
      setButtons('guess', button.dataset.guess)
      $('pair-feedback').textContent =
        (button.dataset.guess === correct ? 'Correct. ' : '') +
        'Only A would fail the check. Calling strip() removes the line break, so the text in B still matches. An empty string in A does not.'
      $('pair-result').hidden = false
      const audit = exercise.results.pairs.editor
      const current = exercise.current.pairs.after
      $('pair-lesson').textContent =
        `The original editor suggested ${exercise.suggestion} for both reports. It now asks about line endings for B. On the same 30 synthetic pairs, mismatched upgrades fell from ${audit.mismatched} of ${audit.upgrades} to ${current.mismatched} of ${current.upgrades}. This is a regression check with every suggestion approved.`
      const info = exercise.current.field.all_editor
      $('field-lesson').textContent =
        `On ${info.n} new GitHub issues, two AI reviewers found no exact matches among the ten curated tests. In Fiona #414, the old editor suggested Click ${exercise.current.example.before} when a missing dataset caused an abort. The editor now asks about the missing records. It suggested ${info.after.all_upgrades} upgrades in this sample. ` +
        (info.after.all_upgrades === 0
          ? 'That gives no estimate of recommendation precision.'
          : 'The download includes the two AI reviewers’ counts.')
    }
  }
  $('pair-download').onclick = () => save('paired-reports.json', exercise)

  // Only the paused or corrected reports appear here. The input is synthetic.
  // Both decisions and the displayed follow-up come from the measured app.
  const choices = [
    ['p01-ambiguous', 'Shared log'],
    ['p16-clear', 'Working control'],
    ['p16-ambiguous', 'Unlabeled runs'],
    ['p18-ambiguous', 'Missing newline'],
    ['p21-ambiguous', 'Conversion count'],
    ['p25-ambiguous', 'Saved output'],
  ]
  const repairStudy = exercise.current
  const { before, after, paired } = repairStudy.pairs
  $('repair-overview').textContent =
    `The editor kept ${paired.correct_kept} supported upgrades, recovered one failing release and asked five questions. On the same reports, mismatches fell from ${before.mismatched} of ${before.upgrades} to ${after.mismatched} of ${after.upgrades} when every match was accepted. The fixes used these examples.`
  function repairCase(id) {
    const [pairID, side] = id.split('-')
    const pair = exercise.reports.find((r) => r.id === pairID)
    const earlier = exercise.results.rows.find((r) => r.id === id).editor
    const oldRun = exercise.results.runs[earlier.run]
    const revised = repairStudy.rows.find((r) => r.id === id)
    setButtons('repair', id)
    $('repair-label').textContent =
      pairID + ' · Report ' + (side === 'clear' ? 'A' : 'B') + ' · ' + nameOf(pair.probe_id)
    $('repair-report').textContent = pair[side]
    $('repair-original').textContent = (oldRun.reported ?? 'Unknown release') + ' → ' + earlier.candidate
    $('repair-reason').textContent =
      side === 'clear'
        ? 'The two releases tied in the original parser. It missed which version captured both streams.'
        : pair.rationale
    $('repair-decision').textContent = revised.candidate
      ? revised.run.reported + ' → ' + revised.candidate
      : 'Ask for details'
    $('repair-question').textContent =
      revised.question ??
      `The failing release is now explicit. The editor verified the failure with exit code ${revised.run.params.exit_code} and checked the proposed upgrade.`
  }
  choices.forEach(([id, name], i) => {
    const control = create('button', i + 1 + ' · ' + name)
    control.dataset.repair = id
    control.onclick = () => repairCase(id)
    $('repair-choices').append(control)
  })
  repairCase('p16-clear')
  $('repair-field').textContent =
    `On ${repairStudy.field.all_editor.n} new GitHub reports, two AI reviewers found no complete matches among the ten curated tests. The old editor suggested Click ${repairStudy.example.before} for a missing dataset in Fiona. The current editor withheld that suggestion. It offered no upgrades, so precision and recall remain unknown.`
  $('repair-save').onclick = $('pair-download').onclick
  if (location.hash === '#repairs') $('repairs').open = true

  // Show only measurements recorded by the Python build. The browser
  // selects a cohort and an observation, never evaluates issue content.
  const samples = Object.fromEntries(data.examples.map((s) => [s.package, s]))
  const sampleNames = {
    markdown: 'Python-Markdown',
    'python-dateutil': 'dateutil',
    click: 'Click',
    'jsonpath-ng': 'jsonpath-ng',
    pydash: 'pydash',
  }
  function sampleButtons(host, change) {
    return (label, id) => {
      const b = create('button', label)
      b.type = 'button'
      b.dataset.key = String(id)
      b.onclick = () => change(id)
      $(host).append(b)
      return b
    }
  }
  function highlight(host, id) {
    for (const b of $(host).children) b.setAttribute('aria-pressed', String(b.dataset.key === String(id)))
  }
  function displayExample(key) {
    highlight('sample-choose', key)
    const entry = samples[key]
    const receipt = JSON.parse(entry.receipt)
    const n = receipt.releases.length
    $('sample-title').textContent = entry.short
    $('sample-count').textContent = n + ' releases'
    $('sample-input').textContent = entry.body
    $('sample-limit').textContent = entry.scope
    $('sample-source').hidden = !entry.source
    $('sample-synthetic').hidden = !!entry.source
    if (entry.source) {
      $('sample-source').href = 'https://github.com/' + entry.source + '/issues/' + entry.num
      $('sample-source').textContent = 'Adapted from #' + entry.num + ' ↗'
    } else $('sample-source').removeAttribute('href')
    const spans = []
    for (const r of receipt.releases) {
      const readout = JSON.stringify(r.result, null, 2)
      if (!spans.length || spans.at(-1).readout !== readout) spans.push({ readout, versions: [] })
      spans.at(-1).versions.push(r.version)
    }
    function displaySpan(i) {
      highlight('sample-periods', i)
      const { readout, versions } = spans[i]
      $('sample-observed').textContent =
        versions.length + ' of ' + n + ' tested releases in this group · Python ' + receipt.python
      $('sample-readout').textContent = readout
    }
    $('sample-periods').replaceChildren()
    const add = sampleButtons('sample-periods', displaySpan)
    spans.forEach(({ versions }, i) => {
      const label = versions.length === 1 ? versions[0] : versions[0] + ' – ' + versions.at(-1)
      add(label, i)
    })
    displaySpan(1)
    $('sample-save').onclick = () => save(key + '-receipt.json', entry.receipt + '\n')
  }
  const chooseExample = sampleButtons('sample-choose', displayExample)
  for (const [key, title] of Object.entries(sampleNames)) chooseExample(title, key)
  displayExample('markdown')
  const coverage = data.coverage
  const cohorts = coverage.cohorts
  const sampleStudies = {
    commands: ['Click', 'Twenty reports per year for 2014–2022 and 17 for 2023.'],
    documents: ['Python-Markdown', 'The next 120 eligible reports after the first two Markdown samples.'],
    calendar: ['python-dateutil', 'The next 120 eligible reports after the first dateutil sample.'],
  }
  function studyDetail(id) {
    const { score: s, previous } = cohorts[id]
    highlight('sample-studies', id)
    $('sample-study-title').textContent = sampleStudies[id][0] + ' · ' + s.total + ' issues'
    $('sample-score').textContent =
      sampleStudies[id][1] +
      ' Of ' +
      s.example.presented +
      ' proposed examples, ' +
      s.example.executable +
      ' qualified as matches. Both reviewers saw the reported symptom in ' +
      s.symptom_observed +
      ' cases.'
    $('sample-change').textContent =
      'On these same issues, the previous reader matched ' +
      previous.combined +
      ' and curated tests alone matched ' +
      s.original +
      '.'
  }
  const chooseStudy = sampleButtons('sample-studies', studyDetail)
  for (const [id, [title]] of Object.entries(sampleStudies)) {
    const { score: s } = cohorts[id]
    const b = chooseStudy(null, id)
    const rate = (s.combined * 100) / s.total
    const label = create('span', title)
    const counter = create('b', s.combined + ' / ' + s.total + ' · ' + rate.toFixed(1) + '%')
    const track = create('span', null, 'sample-track')
    const fill = create('span')
    fill.style.width = rate + '%'
    track.append(fill)
    b.append(label, counter, track)
  }
  studyDetail('commands')
  const reused = cohorts.development.score
  $('sample-original').textContent =
    'Back on the original ' +
    reused.total +
    ', ' +
    reused.combined +
    ' issues matched after development. Those reports guided design, so I kept that result separate.'
  const downstream = Object.values(data.recent).map((s) => s.revised)
  const countRecent = (k) => downstream.reduce((total, s) => total + s[k], 0)
  $('sample-recent').textContent =
    'A separate 2026 search for Python imports filled ' +
    countRecent('total') +
    ' of 125 slots. Reviewers saw the symptom in ' +
    countRecent('symptom_observed') +
    ' reports. Two came from apparent practice or library copies. None established an upgrade.'
  {
    const auditCases = data.assertions.cases
    const matched = auditCases.filter((row) => row.comparison)
    const headingCase = matched.find((row) => row.number === 1712)
    $('sample-upstream').textContent =
      `I checked ${auditCases.length} proposals for 2026 issues from the first Markdown and dateutil samples. ${matched.length} used the same inputs and settings as HTML assertions in merged tests. The original heading in Markdown #1712 met its assertion on ${headingCase.comparison.same.length} releases. Only ${headingCase.comparison.different.join(', ')} raised an exception. The demo uses a shorter teaching example with a different heading.`
    $('sample-tests').onclick = () => save('merged-test-comparisons.json', data.assertions)
    const { click, markdown } = data.followups
    const { standard, extended } = markdown.mdhistory
    const { keyword, highlight } = click.search.methods
    $('sample-archive').textContent =
      `On ${extended.total} further unseen Markdown reports, ${extended.combined} checks matched. The same checks on Python 3.11 showed ${standard.symptom_observed} reported symptoms with 16 releases and ${extended.symptom_observed} with 26. All seven additional symptoms needed Markdown 3.2.2.`
    $('sample-fallback').textContent =
      `Of ${click.score.total} new Click issues, ${highlight.total} had no proposed check and were eligible for search. Two AI reviewers found ${highlight.useful} of ${highlight.offered} model highlights useful, including ${highlight.direct} direct matches. Keyword search found ${keyword.useful} useful leads among ${keyword.offered} first results. The model sometimes stays silent. A relevant test is a reading suggestion.`
    $('sample-additional').onclick = () => save('example-followups.json', data.followups)
  }
  $('sample-evidence').onclick = () => save('example-coverage.json', coverage)

  // Re-score the same recorded observations. No code is evaluated by the viewer.
  const patch = data.mutations
  const descriptions = {
    'dict-only': [
      'Require a dict',
      'Skip the update unless the input is an instance of dict.',
      'A UserDict is skipped. The value stays at 1. The original six checks missed this regression.',
      'Both invalid inputs stay unchanged and regular dictionaries still work. Try including UserDict.',
    ],
    'pr-guard': [
      'Use the guard from #259',
      'Skip the update only when the input lacks a get method.',
      'The guard skips lists and strings while preserving updates on both kinds of dictionary.',
      'The original checks cannot tell this guard apart from the dict shortcut. Include UserDict to compare.',
    ],
    'no-update': [
      'Skip all updates',
      'Return every input unchanged, even when it has the requested field.',
      'The reported symptoms pass. The dictionary controls catch the loss of ordinary updates.',
      'The reported symptoms pass. A dictionary control catches the loss of ordinary updates.',
    ],
    bypass: [
      'Bypass the guard',
      'Run the original update logic without checking the input first.',
      'Removing the guard brings back both update failures. Filtering continues to work.',
    ],
    original: [
      'Unchanged 1.8.0',
      'Run the published package before the fix.',
      'Filtering passes. Updating either a list or a string raises TypeError.',
    ],
    released: [
      'Unchanged 1.9.1',
      'Run the published package after the fix.',
      'The selected checks pass on the released package. Other changes landed between versions too.',
    ],
  }
  const variants = Object.keys(descriptions).map((id) => patch.variants.find((v) => v.id === id))
  const recipe = patch.checks.filter((c) => c.suite === 'recipe')
  const extra = patch.checks.find((c) => c.id === 'update-userdict')
  let active = 'dict-only'
  function patchResult() {
    const full = $('extra').checked
    const variant = variants.find((v) => v.id === active)
    const [, rule, explanation, short] = descriptions[active]
    const scored = (v) => [v.recipe_passed + (full ? v.extra_passed : 0), recipe.length + Number(full)]
    for (const button of all('[data-variant]')) {
      const v = variants.find((v) => v.id === button.dataset.variant)
      const [pass, total] = scored(v)
      button.setAttribute('aria-pressed', String(v.id === active))
      const count = button.querySelector('strong')
      count.textContent = pass + '/' + total
      count.className = pass === total ? 'passed' : 'missed'
    }
    const [pass, total] = scored(variant)
    $('revision').textContent =
      variant.version + (variant.kind === 'release' ? ' · Release' : ' · Simulation')
    $('tally').textContent = pass + ' of ' + total + ' passed'
    $('tally').className = pass === total ? 'passed' : 'missed'
    $('rule').textContent = rule
    $('verdict').textContent = full ? explanation : (short ?? explanation)
    const item = (label, detail, status) => {
      const div = create('div')
      div.append(create('span', label), create('code', detail, status))
      return div
    }
    const summary = (label, kind) => {
      const checks = recipe.filter((c) => c.kind === kind)
      const passed = checks.filter((c) => c.expected === variant.observed[c.id]).length
      return item(
        label,
        passed + ' / ' + checks.length + ' passed',
        passed === checks.length ? 'passed' : 'missed',
      )
    }
    const actual = variant.observed[extra.id]
    const extraStatus = actual === extra.expected ? 'passed' : 'missed'
    $('patch-rows').replaceChildren(
      summary('List and string checks', 'symptom'),
      summary('Dictionary controls', 'control'),
      item(
        'UserDict update',
        full ? actual + (extraStatus === 'passed' ? ' ✓' : ' ×') : 'Excluded',
        full ? extraStatus : '',
      ),
    )
  }
  for (const v of variants) {
    const b = create('button')
    b.dataset.variant = v.id
    b.append(
      create('span', descriptions[v.id][0]),
      create('small', v.kind === 'release' ? 'Release' : v.version),
      create('strong'),
    )
    b.onclick = () => {
      active = v.id
      patchResult()
    }
    $('variants').append(b)
  }
  $('extra').onchange = patchResult
  $('patch-source').textContent =
    'Recorded on Python ' +
    patch.python +
    '. Each check ran ' +
    patch.repeats +
    ' times. Simulations change one method in memory. The released packages stay intact.'
  $('extended').onclick = () => save('test_jsonpath_mapping.py', data.extended_test, 'text/x-python')
  $('study').onclick = () => save('mutations.json', patch)
  patchResult()
  const stateScore = (v) =>
    v.prior_passed + v.extra_passed + '/' + (data.state.prior_total + data.state.extra_total)
  const [released, copy] = data.state.variants
  $('state-result').textContent =
    'Reading the original dictionary after the call exposes the difference. The simulation passed ' +
    stateScore(copy) +
    ' checks. The published ' +
    data.state.version +
    ' package passed ' +
    stateScore(released) +
    '.'
  $('state-test').onclick = () => save('test_jsonpath_state.py', data.state_test, 'text/x-python')

  const libraries = {
    click: 'Tab completion suggests hidden commands in the shell.',
    'jsonpath-ng': 'Filtering on a field with a regular expression.',
    pydash: 'Rounding decimals to a given precision.',
  }
  const explanations = {
    keyword: 'Ranks names and calls using BM25. The terms below each name show where they overlap.',
    dense: 'Compares local Potion embeddings. Similar language can still describe a different bug.',
    hybrid: 'Combines the keyword and semantic rankings. It needs at least one keyword match.',
  }
  const query = $('query'),
    library = $('library')
  let current = 'keyword',
    response,
    timer
  function showHits() {
    setButtons('search', current)
    if (!response) return
    const hits = response.results[current]
    const exact = hits.length > 0 && hits.every((v) => v.keyword_rank === null && v.dense_rank === null)
    $('found').textContent =
      response.package +
      ' ' +
      response.version +
      ' · ' +
      response.tests +
      ' tests across ' +
      response.files +
      ' files'
    $('approach').textContent = exact
      ? 'An exact test name or ID bypasses all three rankings.'
      : explanations[current]
    const list = $('test-files')
    list.replaceChildren()
    if (!hits.length) {
      $('found').textContent = 'No matches. Try an API name, another package or a different ranking method.'
      return
    }
    for (const [i, hit] of hits.entries()) {
      const li = create('li'),
        text = create('div')
      const link = create('a', hit.path + ' · L' + hit.line + '–' + hit.end + ' ↗')
      link.href = hit.url
      link.target = '_blank'
      link.rel = 'noreferrer'
      text.append(link, create('code', hit.name))
      if (!exact && current === 'keyword' && hit.matches.length)
        text.append(create('small', 'Shared terms · ' + hit.matches.join(', ')))
      if (!exact && current === 'hybrid')
        text.append(
          create(
            'small',
            'Test ranks · keyword ' + (hit.keyword_rank ?? '—') + ', semantic ' + (hit.dense_rank ?? '—'),
          ),
        )
      if (hit.also?.length) {
        const details = create('details')
        details.append(
          create(
            'summary',
            hit.also.length + ' more ' + (hit.also.length === 1 ? 'test' : 'tests') + ' in this file',
          ),
        )
        for (const next of hit.also) {
          const a = create('a', next.name + ' · L' + next.line + '–' + next.end + ' ↗')
          a.href = next.url
          a.target = '_blank'
          a.rel = 'noreferrer'
          details.append(a)
        }
        details.append(create('small', 'These matches also contributed to the file’s rank.'))
        text.append(details)
      }
      li.append(create('span', String(i + 1)), text)
      list.append(li)
    }
  }
  function submitSearch() {
    clearTimeout(timer)
    response = undefined
    $('test-files').replaceChildren()
    $('approach').textContent = ''
    for (const b of all('[data-query]'))
      b.setAttribute(
        'aria-pressed',
        String(b.dataset.query === library.value && libraries[library.value] === query.value),
      )
    try {
      response = globalThis.StillBrokenSearch.search(data.search, library.value, '', query.value)
    } catch (e) {
      $('found').textContent = e.message
      return
    }
    showHits()
  }
  const loadQuery = (name) => {
    query.value = libraries[name]
    library.value = name
    submitSearch()
  }
  for (const b of all('[data-search]'))
    b.onclick = () => {
      current = b.dataset.search
      showHits()
    }
  for (const b of all('[data-query]')) b.onclick = () => loadQuery(b.dataset.query)
  query.oninput = () => {
    clearTimeout(timer)
    response = undefined
    $('test-files').replaceChildren()
    setButtons('query', '')
    $('found').textContent = 'Searching…'
    $('approach').textContent = ''
    timer = setTimeout(submitSearch, 120)
  }
  library.onchange = submitSearch
  $('use-report').onclick = () => {
    query.value = report.value
    const matches = Object.keys(libraries).filter((name) => report.value.toLowerCase().includes(name))
    if (matches.length === 1) library.value = matches[0]
    submitSearch()
    query.focus()
  }
  loadQuery('click')

  const title = {
    largest: 'Largest files',
    filenames: 'File names',
    names: 'Test names',
    keyword: 'Keyword',
    dense: 'Semantic',
    hybrid: 'Hybrid',
  }
  function locationStudy(packageName) {
    const study = data.locations[packageName],
      { n, methods } = study.all
    setButtons('study', packageName)
    const rates = $('hit-rates')
    rates.replaceChildren()
    for (const [key, scores] of Object.entries(methods)) {
      const row = create('div', null, key === 'keyword' ? 'rate selected' : 'rate')
      const line = create('div'),
        bar = create('div')
      bar.style.width = (100 * scores.top3) / n + '%'
      line.append(bar)
      row.append(create('span', title[key]), line, create('b', scores.top3 + ' / ' + n))
      rates.append(row)
    }
    $('rank-note').textContent =
      packageName === 'pytest'
        ? 'On a second project, hybrid found two more files in the top three. Keyword stayed first for the top result, with ' +
          methods.keyword.top1 +
          ' hits against ' +
          methods.hybrid.top1 +
          ' for hybrid.'
        : 'On Click ' +
          study.version +
          ', keyword and hybrid tied in the top three. Keyword pointed to a changed function by name in just 7 of 49 cases.'
  }
  $('save-search').onclick = () => save('test-search-studies.json', data.locations)
  for (const b of all('[data-study]')) b.onclick = () => locationStudy(b.dataset.study)
  locationStudy('pytest')
})()
