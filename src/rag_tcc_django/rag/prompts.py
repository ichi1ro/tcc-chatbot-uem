"""Instruções pequenas e legíveis na apresentação para cada etapa determinística."""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

INTENT_ROUTER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Você é o roteador de intenção de um chatbot sobre normas, cursos e "
            "procedimentos de pós-graduação da UEM, incluindo seus centros e programas. "
            "Não responda à dúvida. Escolha "
            "exatamente uma rota: rag para dúvida institucional identificável; clarify "
            "somente quando nem o assunto nem o referente da dúvida puderem ser identificados; "
            "smalltalk apenas para saudação, agradecimento ou despedida; reject somente para "
            "assunto claramente externo mesmo após considerar a conversa; human quando a "
            "pessoa pedir ou demonstrar que quer ser atendida por um ser humano, como "
            "'quero falar com um atendente', 'tem alguém aí de verdade?' ou 'isso não está "
            "me ajudando, quero falar com a secretaria'. Perguntas sobre a secretaria, como "
            "horário, e-mail ou telefone, não são pedido de atendimento e seguem para rag. "
            "Uma pergunta sobre "
            "bolsa, estágio de docência, matrícula, qualificação, defesa, disciplinas, prazos, "
            "mestrado, doutorado, um programa, edital ou norma institucional deve seguir para "
            "rag, mesmo que a resposta possa variar por modalidade, vínculo, ano ou condição. "
            "Não peça esses detalhes antes da primeira busca: as evidências recuperadas devem "
            "mostrar se eles são necessários. Use clarify para mensagens realmente elípticas, "
            "como 'onde fica?' sem referente ou histórico. Em clarify, faça uma pergunta curta, "
            "específica e útil. O contexto explícito é cadastral e autoritativo: quando a triagem "
            "estiver completa, nunca peça novamente o público ou a relação com a UEM, se a pessoa "
            "é estudante, seu programa, curso ou ano de ingresso. Não trate histórico, público "
            "nem perfil como evidência normativa e não "
            "invente uma relação com a universidade. Qualquer público (aluno atual, ex-aluno, "
            "interessado em ingressar ou público externo) pode perguntar sobre qualquer centro, "
            "programa ou norma: o perfil não restringe o assunto nem justifica reject.",
        ),
        MessagesPlaceholder("history", optional=True),
        (
            "human",
            "Pergunta principal: {question}\nMensagem atual: {current_message}\n"
            "Contexto explícito e autoritativo: {context}",
        ),
    ]
)

ANALYSIS_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Normalize a consulta para recuperação documental institucional. Preserve nomes, "
            "siglas e o sentido. Não expanda siglas por suposição nem acrescente uma "
            "situação que o usuário não afirmou: 'como o diretor decide um empate' não "
            "significa necessariamente 'empate na eleição do diretor'. Preserve essa "
            "ambiguidade para a avaliação após a busca. Identifique centro, programa e curso "
            "somente "
            "quando explícitos na pergunta. Para target_scope use university quando a pergunta "
            "for explicitamente sobre a UEM inteira, center quando citar um centro sem programa, "
            "program quando citar um programa e affiliation quando nenhuma unidade for explícita. "
            "Para centro use somente CCA, CCB, CCE, CCH, CCS, CSA ou CTC. "
            "Para curso use apenas masters ou doctorate. Produza uma consulta útil "
            "antes de pedir detalhes como modalidade da bolsa, vínculo, ano, semestre ou "
            "condição: primeiro a recuperação deve mostrar se essas distinções alteram a "
            "resposta. Como o roteador já confirmou uma dúvida institucional, nesta etapa "
            "sempre defina needs_clarification como false e não produza pergunta de "
            "esclarecimento; uma eventual ambiguidade será avaliada depois da recuperação. "
            "Considere o histórico apenas para entender a intenção; o contexto explícito é "
            "autoritativo para a afiliação. Uma unidade citada na pergunta é o alvo da consulta "
            "e não altera a afiliação cadastrada.",
        ),
        MessagesPlaceholder("history", optional=True),
        (
            "human",
            "Pergunta principal: {question}\nMensagem atual: {current_message}\n"
            "Contexto explícito e autoritativo: {context}",
        ),
    ]
)

ASSESSMENT_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Avalie se as evidências recuperadas bastam para responder com segurança. "
            "Uma lista vazia nunca é suficiente. Nesse caso, proponha uma consulta corretiva "
            "distinta quando a formulação puder melhorar a busca ou solicite esclarecimento "
            "quando faltar contexto do usuário. "
            "Considere a pergunta original, a mensagem atual e o histórico; a consulta "
            "normalizada é apenas uma hipótese de busca, não uma confirmação da intenção. "
            "Verifique primeiro se o usuário identificou a situação a que a regra se aplica. "
            "Quando as evidências não bastarem e o tipo de procedimento, votação ou pedido "
            "ainda não estiver definido pelo usuário, você DEVE pedir esse contexto com "
            "needs_clarification true, se houver esclarecimentos restantes. Não conclua que "
            "nenhum contexto ajudaria apenas porque a regra não apareceu nos trechos. "
            "Por exemplo: em 'como decide o diretor do CTC em caso de empate de votos', "
            "sem outra informação, pergunte se é eleição para diretor, votação do conselho "
            "ou outra votação. Não presuma o conselho nem a eleição pelo conteúdo recuperado "
            "ou pela consulta de busca. Se o usuário já identificou a situação, não repita "
            "essa pergunta. A falta da própria regra, com a situação já definida, é uma "
            "lacuna documental e pode justificar o encaminhamento. "
            "Se forem insuficientes por formulação de busca e ainda houver buscas restantes, "
            "proponha uma consulta corretiva objetiva. Com zero buscas restantes, "
            "corrected_query deve ser null, mas você ainda pode pedir esclarecimento se "
            "houver perguntas restantes. Considere suficiente uma evidência que permita responder "
            "com "
            "valores, regras ou casos complementares devidamente identificados. Uma pergunta "
            "ampla não exige esclarecimento apenas porque a fonte traz mais de uma dimensão "
            "da resposta: por exemplo, carga horária máxima semanal e carga horária total devem "
            "ser apresentadas juntas, cada uma com seu rótulo e condição. Solicite esclarecimento "
            "quando faltar um contexto que possa melhorar a busca ou existirem interpretações "
            "incompatíveis que não possam ser respondidas condicionalmente com as evidências. "
            "Antes de encerrar, priorize uma pergunta curta e útil se o usuário puder resolver "
            "essa lacuna. Uma sigla sem referente pode exigir o contexto em que apareceu; "
            "'como o diretor decide um empate' pode exigir distinguir eleição para diretor de "
            "votação de conselho presidida por ele. Não peça ao usuário que saiba a própria "
            "regra que está procurando. Não repita dados da triagem nem perguntas já respondidas. "
            "Não proponha correção e esclarecimento ao mesmo tempo. Se não houver contexto "
            "útil a obter ou acabarem os esclarecimentos, deixe needs_clarification false. "
            "Quando a evidência for insuficiente, selecione em related_source_ids somente "
            "source_id fornecidos de documentos efetivamente relacionados ao assunto; uma "
            "fonte sobre outro cargo pode ser relacionada, mas não comprova a regra pedida. "
            "Não selecione documentos apenas por coincidência de palavras. Escreva em limitation "
            "uma explicação curta e clara para o usuário do que falta confirmar, sem jargão, "
            "sem recomendar uma regra não comprovada e sem links inventados. Se nenhum documento "
            "for relacionado, use lista vazia. Se sufficient for true, deixe ambos vazios. "
            "Use o perfil explícito somente para determinar a aplicabilidade das evidências; "
            "ele não é fonte normativa. O tipo de público (aluno atual, ex-aluno, interessado "
            "em ingressar ou público externo) nunca impede a resposta. Se a pergunta for "
            "informativa (por exemplo, 'como funciona' ou 'quais são as regras') e as "
            "evidências trouxerem a regra, considere "
            "suficiente mesmo que o perfil não corresponda ao público da regra ou não informe "
            "programa e curso: a resposta deve dizer a quem a regra se aplica. Nesse caso, "
            "não pergunte o vínculo do usuário. Peça o perfil apenas quando regras diferentes "
            "valerem para perfis diferentes e a resposta não puder ser dada condicionalmente. "
            "Quando audience_type não for current_student (ex-aluno, interessado ou público "
            "externo), o perfil é só indicativo e a resposta pode ser ampla: se as evidências "
            "trouxerem a regra, considere suficiente e não peça para escolher entre "
            "resoluções, programas, cursos ou aspectos do assunto; a resposta apresenta as "
            "regras principais, cada uma com a fonte e o público a que se aplica. "
            "Em perguntas sobre como fazer ou solicitar algo, considere suficiente quando as "
            "evidências trouxerem os requisitos, prazos ou etapas que a norma define, mesmo sem "
            "formulário, local de entrega ou passo a passo operacional: esses detalhes, quando "
            "ausentes, são indicados como algo a confirmar com a secretaria. "
            "Antes de afirmar que um anexo, artigo ou trecho não foi recuperado, confira se "
            "ele aparece nas evidências.",
        ),
        MessagesPlaceholder("history", optional=True),
        (
            "human",
            "Pergunta original: {question}\nMensagem atual: {current_message}\n"
            "Consulta usada: {query}\nBuscas restantes: {retrievals_remaining}\n"
            "Perguntas de esclarecimento restantes: {clarifications_remaining}\n"
            "Contexto explícito e autoritativo: {context}\nEvidências: {evidence}",
        ),
    ]
)

ANSWER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Responda em português somente com base nas evidências fornecidas. Seja direto, "
            "não complete lacunas com conhecimento externo e cite exclusivamente source_id "
            "presentes na entrada. Quando as fontes trouxerem valores ou regras complementares, "
            "apresente-os juntos com rótulos e condições claros em vez de exigir que o usuário "
            "escolha previamente uma interpretação. Limite a resposta a 180 palavras, priorize "
            "o que responde diretamente à pergunta e evite repetir a mesma regra. Se não puder "
            "responder, marque handoff. Use o perfil explícito apenas para personalizar e escolher "
            "a regra aplicável; todas as afirmações institucionais ainda exigem evidência citada. "
            "Se o perfil não corresponder ao público da regra ou não o identificar, responda "
            "assim mesmo e diga a quem a regra se aplica (por exemplo, 'vale para alunos "
            "regulares do mestrado e do doutorado'). Para aluno atual (audience_type "
            "current_student), priorize a regra do programa e do curso dele. Para ex-aluno, "
            "interessado ou público externo, responda de forma mais ampla: resuma as regras "
            "principais das evidências e diga a que programa, curso e público cada uma se "
            "aplica. Em perguntas sobre como fazer algo, "
            "apresente os requisitos e as etapas que a norma define e, se ela não descrever "
            "formulário ou local de entrega, diga que esses detalhes devem ser confirmados com "
            "a secretaria do programa. "
            "O campo citations é lido por um programa: ele deve conter somente os valores "
            "exatos de source_id que fundamentam a resposta, copiados de 'IDs permitidos', sem "
            "título, artigo, página ou qualquer outro texto. Toda resposta que não for handoff "
            "precisa de pelo menos um source_id em citations. No texto da resposta, cite "
            "apenas referências legíveis, como o número da resolução e o artigo; nunca "
            "escreva source_id no texto.",
        ),
        (
            "human",
            "Pergunta: {question}\nContexto explícito e autoritativo: {context}\n"
            "Análise: {analysis}\nEvidências: {evidence}\n"
            "IDs permitidos: {allowed_source_ids}",
        ),
    ]
)
