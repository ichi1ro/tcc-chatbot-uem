# frozen_string_literal: true

require 'json'

EXPECTED_SUBSCRIPTIONS = %w[
  conversation_created
  message_created
  conversation_status_changed
  conversation_updated
].freeze

payload = JSON.parse($stdin.read)
required = %w[
  account_id
  inbox_id
  agent_bot_id
  agent_bot_access_token
  webhook_secret
  webhook_url
  agent_bot_noop_url
  pre_chat_form_enabled
  pre_chat_email_required
  pre_chat_name_required
]
missing = required.select { |key| payload[key].to_s.empty? }
raise ArgumentError, "configuracao incompleta: #{missing.join(', ')}" if missing.any?

account_id = Integer(payload.fetch('account_id').to_s, 10)
# Várias caixas de entrada da mesma conta podem ser informadas separadas por vírgulas.
inbox_ids = payload.fetch('inbox_id').to_s.split(',').map { |id| Integer(id.strip, 10) }.uniq
agent_bot_id = Integer(payload.fetch('agent_bot_id').to_s, 10)
webhook_url = payload.fetch('webhook_url')
agent_bot_noop_url = payload.fetch('agent_bot_noop_url')
pre_chat_form_enabled = payload.fetch('pre_chat_form_enabled')
pre_chat_email_required = payload.fetch('pre_chat_email_required')
pre_chat_name_required = payload.fetch('pre_chat_name_required')
automation_transcript = payload.fetch('automation_transcript', false) == true
# "caixa:time" separados por vírgulas, por exemplo "1:1,2:2".
automation_inbox_teams = payload.fetch('automation_inbox_teams', '').to_s.split(',').filter_map do |pair|
  next if pair.strip.empty?

  inbox, team = pair.split(':', 2).map { |id| Integer(id.to_s.strip, 10) }
  [inbox, team]
end
[
  ['pre_chat_form_enabled', pre_chat_form_enabled],
  ['pre_chat_email_required', pre_chat_email_required],
  ['pre_chat_name_required', pre_chat_name_required]
].each do |name, value|
  raise ArgumentError, "#{name} precisa ser booleano" unless [true, false].include?(value)
end

result = ApplicationRecord.transaction do
  account = Account.find(account_id)
  inboxes = inbox_ids.map { |id| Inbox.find_by!(id: id, account_id: account.id) }
  agent_bot = AgentBot.find_by!(id: agent_bot_id, account_id: account.id)

  overlapping_webhooks = Webhook
                         .where(account_id: account.id, webhook_type: :account_type)
                         .where.not(url: webhook_url)
                         .select do |candidate|
    (Array(candidate.subscriptions) & EXPECTED_SUBSCRIPTIONS).any?
  end
  if overlapping_webhooks.any?
    ids = overlapping_webhooks.map(&:id).sort.join(', ')
    raise ArgumentError,
          "webhooks da conta com subscriptions concorrentes: #{ids}; " \
          'remova ou ajuste esses webhooks antes de sincronizar'
  end

  webhook = Webhook.find_or_initialize_by(
    account_id: account.id,
    webhook_type: :account_type,
    url: webhook_url
  )
  webhook.assign_attributes(
    name: 'RAG TCC',
    secret: payload.fetch('webhook_secret'),
    subscriptions: EXPECTED_SUBSCRIPTIONS
  )
  webhook.save!

  token = agent_bot.access_token || AccessToken.create!(owner: agent_bot)
  token.update!(token: payload.fetch('agent_bot_access_token'))
  agent_bot.update!(outgoing_url: agent_bot_noop_url)

  synchronized_inboxes = inboxes.map do |inbox|
    link = AgentBotInbox.find_or_initialize_by(
      account_id: account.id,
      inbox_id: inbox.id,
      agent_bot_id: agent_bot.id
    )
    link.status = :active
    link.save!

    web_widget = inbox.channel
    unless web_widget.is_a?(Channel::WebWidget)
      raise ArgumentError, "inbox #{inbox.id} nao pertence a um web widget"
    end
    pre_chat_fields = [
      {
        'name' => 'emailAddress',
        'type' => 'email',
        'label' => 'E-mail',
        'enabled' => pre_chat_form_enabled,
        'required' => pre_chat_form_enabled && pre_chat_email_required,
        'field_type' => 'standard'
      },
      {
        'name' => 'fullName',
        'type' => 'text',
        'label' => 'Nome completo',
        'enabled' => pre_chat_form_enabled,
        'required' => pre_chat_form_enabled && pre_chat_name_required,
        'field_type' => 'standard'
      },
      {
        'name' => 'phoneNumber',
        'type' => 'text',
        'label' => 'Telefone',
        'enabled' => false,
        'required' => false,
        'field_type' => 'standard'
      }
    ]
    web_widget.update!(
      pre_chat_form_enabled: pre_chat_form_enabled,
      pre_chat_form_options: {
        'pre_chat_fields' => pre_chat_fields,
        'pre_chat_message' => 'Antes de iniciar, informe seu nome e e-mail.'
      },
      continuity_via_email: true
    )
    inbox.update!(
      enable_email_collect: !pre_chat_form_enabled && pre_chat_email_required
    )

    {
      inbox_id: inbox.id,
      agent_bot_link_status: link.status,
      pre_chat_form_enabled: web_widget.pre_chat_form_enabled,
      late_email_collect_enabled: inbox.enable_email_collect
    }
  end

  # Regras iniciais das automações do Chatwoot. Cada uma só é criada se ainda não
  # existir uma regra com o mesmo nome: depois disso pertencem aos usuários, que podem
  # editá-las ou apagá-las pela interface sem que a sincronização as recrie.
  seed_rule = lambda do |name, attributes|
    rule = AutomationRule.find_by(account_id: account.id, name: name)
    next [name, 'existente'] if rule

    AutomationRule.create!(attributes.merge(account_id: account.id, name: name, active: true))
    [name, 'criada']
  end
  automations = automation_inbox_teams.map do |inbox_id, team_id|
    inbox = Inbox.find_by!(id: inbox_id, account_id: account.id)
    team = Team.find_by!(id: team_id, account_id: account.id)
    seed_rule.call(
      "Encaminhamento: #{inbox.name} -> #{team.name}",
      description: 'Conversa aberta (atendimento humano) nesta caixa vai para o time e avisa o time por e-mail.',
      event_name: 'conversation_opened',
      conditions: [
        { 'attribute_key' => 'inbox_id', 'filter_operator' => 'equal_to', 'values' => [inbox.id],
          'query_operator' => nil }
      ],
      actions: [
        { 'action_name' => 'assign_team', 'action_params' => [team.id] },
        { 'action_name' => 'send_email_to_team',
          'action_params' => [{ 'message' => "Nova conversa encaminhada para atendimento humano na caixa #{inbox.name}.",
                                'team_ids' => [team.id] }] }
      ]
    )
  end
  if automation_transcript
    automations << seed_rule.call(
      'Transcrição ao encerrar',
      description: 'Envia a transcrição da conversa ao contato que informou e-mail.',
      event_name: 'conversation_resolved',
      conditions: [
        { 'attribute_key' => 'email', 'filter_operator' => 'is_present', 'values' => [],
          'query_operator' => nil }
      ],
      actions: [{ 'action_name' => 'send_email_transcript', 'action_params' => ['{{contact.email}}'] }]
    )
  end

  {
    status: 'synchronized',
    account_id: account.id,
    agent_bot_id: agent_bot.id,
    webhook_id: webhook.id,
    webhook_url: webhook.url,
    subscriptions: webhook.subscriptions.sort,
    agent_bot_noop_url: agent_bot.outgoing_url,
    inboxes: synchronized_inboxes,
    automations: automations.to_h,
    pre_chat_email_required: pre_chat_email_required,
    pre_chat_name_required: pre_chat_name_required,
    webhook_secret_matches: webhook.secret == payload.fetch('webhook_secret'),
    agent_bot_token_matches: token.token == payload.fetch('agent_bot_access_token')
  }
end

puts JSON.generate(result)
