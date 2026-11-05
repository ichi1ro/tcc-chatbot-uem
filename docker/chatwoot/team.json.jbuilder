json.id resource.id
json.name resource.name
json.description resource.description
json.allow_auto_assign resource.allow_auto_assign
json.icon resource.icon
json.icon_color resource.icon_color
json.account_id resource.account_id

# Chatwoot 4.16.0 autentica esta rota também com AgentBot, mas o modelo
# original pressupõe que Current.user sempre seja User e chama `.teams`.
# AgentBot não expõe essa associação. Para agentes automatizados, a participação é
# falsa; para usuários, o comportamento original permanece idêntico.
json.is_member(
  Current.user.respond_to?(:teams) &&
    Current.user.teams.include?(resource)
)
