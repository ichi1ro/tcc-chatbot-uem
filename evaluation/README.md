# Conjunto ouro do TCC

`gold-set.json` reserva o conjunto institucional versionado e está vazio até o
fornecimento das perguntas reais anonimizadas. `gold-set.schema.json` define
os campos e exige 70 itens de calibração e 30 de teste quando o status for
`frozen`.

Cada pergunta respondível deve indicar ao menos uma fonte oficial. CPF,
matrícula, nome, e-mail, telefone e outros identificadores pessoais não podem
entrar no artefato.

Registros operacionais de perguntas e rodadas são mantidos pelo app Django
`evaluation`.
