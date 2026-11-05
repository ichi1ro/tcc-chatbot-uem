# Fixtures sanitizadas do Chatwoot 4.16.0

O envelope reproduz os campos emitidos por `Message#webhook_data` e
`Conversations::EventDataPresenter#webhook_data` na tag oficial `v4.16.0`.
Nomes, e-mail, telefone, IDs e conteúdo são integralmente fictícios.

Nessa versão, `Contact#webhook_data` não inclui `type`, enquanto
`conversation.meta.sender`, produzido por `Contact#push_event_data`, inclui
`type: "contact"`. A fixture de `message_created` preserva essa assimetria
para cobrir colisões possíveis entre IDs numéricos de contatos e Agent Bots.

Referências de contrato:

- `app/models/message.rb`
- `app/presenters/conversations/event_data_presenter.rb`
- `app/listeners/webhook_listener.rb`
- `app/listeners/agent_bot_listener.rb`
- `lib/webhooks/trigger.rb`

O normalizador deve descartar nome, e-mail, telefone e qualquer outro campo
fora da allowlist antes da persistência operacional.
