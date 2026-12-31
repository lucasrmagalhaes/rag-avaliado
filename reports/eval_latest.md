# Relatório de avaliação

Gerado por `scripts/evaluate.py` a partir do JSON ao lado. Não edite à mão: rode a avaliação de novo.

- Data: 2026-12-31T18:13:47+00:00
- Armazenamento: `postgres`; embeddings: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`; LLM: `mock`
- 451 trechos, k = 5, modo padrão `rrf`, chamadas pagas: 0

## Pisos de qualidade

| Alvo | Métrica | Piso | Medido | Resultado |
| --- | --- | ---: | ---: | :---: |
| original / `rrf` | hit_rate | ≥ 0,86 | 0,940 | passa |
| original / `rrf` | mrr | ≥ 0,72 | 0,790 | passa |
| original / `vector` | hit_rate | ≥ 0,64 | 0,700 | passa |
| original / `lexical` | hit_rate | ≥ 0,82 | 0,900 | passa |
| parafraseado / `rrf` | hit_rate | ≥ 0,56 | 0,640 | passa |
| parafraseado / `vector` | hit_rate | ≥ 0,50 | 0,600 | passa |
| novas / `rrf` | hit_rate | ≥ 0,80 | 0,900 | passa |
| novas / `rrf` | mrr | ≥ 0,62 | 0,725 | passa |
| novas / `vector` | hit_rate | ≥ 0,63 | 0,733 | passa |
| recusa | refusal_rate_sem_relacao | ≥ 0,90 | 1,000 | passa |
| recusa | false_refusal_rate_original | ≤ 0,02 | 0,000 | passa |
| recusa | false_refusal_rate_parafraseado | ≤ 0,04 | 0,000 | passa |
| recusa | false_refusal_rate_novas | ≤ 0,04 | 0,000 | passa |
| recusa | refusal_rate_teste_juridica_fora | ≥ 0,28 | 0,333 | passa |
| recusa | false_refusal_rate_teste_dentro | ≤ 0,15 | 0,125 | passa |

## Original (vocabulário da lei): 50 perguntas

| Modo | Hit@5 | IC 95% (Wilson) | MRR | IC 95% (bootstrap) | Cobertura |
| --- | ---: | :---: | ---: | :---: | ---: |
| `vector` | 0,700 | 0,56 a 0,81 | 0,505 | 0,38 a 0,63 | 0,671 |
| `lexical` | 0,900 | 0,79 a 0,96 | 0,830 | 0,73 a 0,91 | 0,845 |
| **`rrf`** (padrão) | 0,940 | 0,84 a 0,98 | 0,790 | 0,69 a 0,88 | 0,846 |
| `hybrid` | 0,940 | 0,84 a 0,98 | 0,858 | 0,77 a 0,93 | 0,868 |
| `hybrid_rerank` | 0,900 | 0,79 a 0,96 | 0,825 | 0,73 a 0,91 | 0,842 |

Comparação pareada com `rrf` (perguntas em que só um dos dois acerta):

| Modo | Só `rrf` acerta | Só o outro acerta | p (McNemar exato) |
| --- | ---: | ---: | ---: |
| `vector` | 12 | 0 | 0,001 |
| `lexical` | 2 | 0 | 0,500 |
| `hybrid` | 0 | 0 | 1,000 |
| `hybrid_rerank` | 2 | 0 | 0,500 |

Por norma, modo `rrf`:

| Norma | Perguntas | Acertos | Hit@5 | IC 95% | MRR |
| --- | ---: | ---: | ---: | :---: | ---: |
| CDC | 10 | 9 | 0,900 | 0,60 a 0,98 | 0,783 |
| CLT | 6 | 6 | 1,000 | 0,61 a 1,00 | 0,875 |
| Constituição | 8 | 8 | 1,000 | 0,68 a 1,00 | 0,792 |
| LGPD | 18 | 16 | 0,889 | 0,67 a 0,97 | 0,782 |
| Marco Civil da Internet | 8 | 8 | 1,000 | 0,68 a 1,00 | 0,750 |

Posição do primeiro trecho do artigo certo, modo `rrf`: 1ª em 34, 2ª a 5ª em 13, fora dos 5 em 3.

Erros do modo `rrf`: 3 (norma certa, artigo errado: 3). 3 deles nenhum dos cinco modos acerta.

| Pergunta | Esperado | Veio (artigos, em ordem) | Tipo |
| --- | --- | --- | --- |
| `q06` Como a LGPD define consentimento? | lgpd-art-5 | lgpd-art-7, lgpd-art-9, lgpd-art-18, lgpd-art-8 | norma certa, artigo errado (todos os modos erram) |
| `q11` Como deve ser o consentimento para tratar dado pessoal sensível na LGPD? | lgpd-art-11 | lgpd-art-9, lgpd-art-8, lgpd-art-7, lgpd-art-14 | norma certa, artigo errado (todos os modos erram) |
| `q28` Quem é fornecedor segundo o Código de Defesa do Consumidor? | cdc-art-3 | cdc-art-34, cdc-art-51, cdc-art-24, cdc-art-10 | norma certa, artigo errado (todos os modos erram) |

## Parafraseado (linguagem do dia a dia): 50 perguntas

| Modo | Hit@5 | IC 95% (Wilson) | MRR | IC 95% (bootstrap) | Cobertura |
| --- | ---: | :---: | ---: | :---: | ---: |
| `vector` | 0,600 | 0,46 a 0,72 | 0,448 | 0,33 a 0,57 | 0,678 |
| `lexical` | 0,480 | 0,35 a 0,61 | 0,371 | 0,25 a 0,49 | 0,464 |
| **`rrf`** (padrão) | 0,640 | 0,50 a 0,76 | 0,451 | 0,33 a 0,57 | 0,649 |
| `hybrid` | 0,540 | 0,40 a 0,67 | 0,404 | 0,29 a 0,52 | 0,571 |
| `hybrid_rerank` | 0,420 | 0,29 a 0,56 | 0,285 | 0,18 a 0,40 | 0,480 |

Comparação pareada com `rrf` (perguntas em que só um dos dois acerta):

| Modo | Só `rrf` acerta | Só o outro acerta | p (McNemar exato) |
| --- | ---: | ---: | ---: |
| `vector` | 7 | 5 | 0,774 |
| `lexical` | 10 | 2 | 0,039 |
| `hybrid` | 6 | 1 | 0,125 |
| `hybrid_rerank` | 13 | 2 | 0,007 |

Por norma, modo `rrf`:

| Norma | Perguntas | Acertos | Hit@5 | IC 95% | MRR |
| --- | ---: | ---: | ---: | :---: | ---: |
| CDC | 10 | 6 | 0,600 | 0,31 a 0,83 | 0,417 |
| CLT | 6 | 4 | 0,667 | 0,30 a 0,90 | 0,667 |
| Constituição | 8 | 7 | 0,875 | 0,53 a 0,98 | 0,812 |
| LGPD | 18 | 10 | 0,556 | 0,34 a 0,75 | 0,295 |
| Marco Civil da Internet | 8 | 5 | 0,625 | 0,31 a 0,86 | 0,323 |

Posição do primeiro trecho do artigo certo, modo `rrf`: 1ª em 17, 2ª a 5ª em 15, fora dos 5 em 18.

Erros do modo `rrf`: 18 (norma certa, artigo errado: 17, norma errada: 1). 12 deles nenhum dos cinco modos acerta.

| Pergunta | Esperado | Veio (artigos, em ordem) | Tipo |
| --- | --- | --- | --- |
| `p01` Para que serve a lei brasileira de proteção de dados? | lgpd-art-1 | mci-art-11, cf-art-5, lgpd-art-4, lgpd-art-34 | norma certa, artigo errado (todos os modos erram) |
| `p03` Informações sobre religião, saúde ou biometria de alguém têm classificação especial na lei de dados? | lgpd-art-5 | lgpd-art-23, lgpd-art-6, cdc-art-43, lgpd-art-14, lgpd-art-20 | norma certa, artigo errado |
| `p06` O que significa concordar com o uso dos meus dados, segundo a lei de privacidade? | lgpd-art-5 | lgpd-art-27, lgpd-art-17, lgpd-art-26, lgpd-art-18, lgpd-art-2 | norma certa, artigo errado (todos os modos erram) |
| `p07` Uma empresa pode coletar mais informações pessoais do que precisa para o serviço? | lgpd-art-6 | cdc-art-14, cdc-art-43, lgpd-art-23, cdc-art-30, lgpd-art-5 | norma certa, artigo errado (todos os modos erram) |
| `p08` Se eu autorizar, a empresa pode usar minhas informações pessoais? | lgpd-art-7 | lgpd-art-20, lgpd-art-61, mci-art-10, lgpd-art-41, mci-art-7 | norma certa, artigo errado (todos os modos erram) |
| `p12` Um aplicativo quer cadastrar informações de um menino de oito anos. Quem precisa autorizar? | lgpd-art-14 | cdc-art-43, mci-art-20, lgpd-art-9, mci-art-29, cdc-art-64 | norma certa, artigo errado |
| `p15` Uma empresa pode mandar dados de brasileiros para servidores em outro país? | lgpd-art-33 | lgpd-art-4, cf-art-5, lgpd-art-5, lgpd-art-61, mci-art-11 | norma certa, artigo errado (todos os modos erram) |
| `p17` Houve um vazamento de dados na empresa. Quem ela é obrigada a avisar? | lgpd-art-48 | mci-art-12, lgpd-art-18, lgpd-art-43, cdc-art-26, cf-art-5 | norma certa, artigo errado (todos os modos erram) |
| `p20` Alguém pode interceptar o que eu envio pela internet sem autorização de um juiz? | mci-art-7 | mci-art-23, mci-art-15, mci-art-22, mci-art-5, cdc-art-82 | norma certa, artigo errado (todos os modos erram) |
| `p21` A operadora pode deixar um serviço de vídeo mais lento que os outros na minha banda larga? | mci-art-9 | mci-art-21, mci-art-13, cdc-art-39, mci-art-7, lgpd-art-44 | norma certa, artigo errado |
| `p22` A operadora pode passar para terceiros o histórico de quando eu me conectei, sem decisão da Justiça? | mci-art-10 | mci-art-23, cdc-art-15, cdc-art-93, mci-art-22, lgpd-art-44 | norma certa, artigo errado (todos os modos erram) |
| `p28` Quem a lei de proteção de quem compra trata como vendedor ou prestador? | cdc-art-3 | cdc-art-75, cdc-art-13, cdc-art-38, cdc-art-2, cdc-art-66 | norma certa, artigo errado (todos os modos erram) |
| `p29` A loja é obrigada a dizer com clareza quanto custa o produto e que perigos ele oferece? | cdc-art-6 | cdc-art-12, cdc-art-56, cdc-art-58, cdc-art-10, cdc-art-8 | norma certa, artigo errado (todos os modos erram) |
| `p31` Comprei um aparelho com problema e a assistência não consertou em um mês. Quais são as minhas opções? | cdc-art-18 | cdc-art-12, cdc-art-14, lgpd-art-44, cf-art-6, cf-art-5 | norma certa, artigo errado (todos os modos erram) |
| `p34` A loja pode me obrigar a levar um segundo item para vender o que eu quero? | cdc-art-39 | cdc-art-13, cdc-art-49, cdc-art-18, cdc-art-35, mci-art-15 | norma certa, artigo errado (todos os modos erram) |
| `p38` A Constituição protege a minha privacidade e a minha imagem? | cf-art-5 | lgpd-art-17, lgpd-art-2, mci-art-10, mci-art-23, mci-art-8 | norma errada |
| `p45` Pela lei trabalhista de 1943, o que caracteriza alguém como funcionário de uma empresa? | clt-art-3 | clt-art-2, clt-art-477, clt-art-482, clt-art-442 | norma certa, artigo errado |
| `p49` Pela lei trabalhista de 1943, desonestidade do funcionário permite demissão por falta grave? | clt-art-482 | clt-art-487, clt-art-477, clt-art-442, clt-art-2 | norma certa, artigo errado |

## Artigos novos (fora do gabarito dos outros dois): 30 perguntas

| Modo | Hit@5 | IC 95% (Wilson) | MRR | IC 95% (bootstrap) | Cobertura |
| --- | ---: | :---: | ---: | :---: | ---: |
| `vector` | 0,733 | 0,56 a 0,86 | 0,633 | 0,48 a 0,78 | 0,763 |
| `lexical` | 0,733 | 0,56 a 0,86 | 0,619 | 0,46 a 0,77 | 0,706 |
| **`rrf`** (padrão) | 0,900 | 0,74 a 0,97 | 0,725 | 0,59 a 0,85 | 0,858 |
| `hybrid` | 0,767 | 0,59 a 0,88 | 0,667 | 0,51 a 0,81 | 0,740 |
| `hybrid_rerank` | 0,767 | 0,59 a 0,88 | 0,582 | 0,43 a 0,72 | 0,714 |

Comparação pareada com `rrf` (perguntas em que só um dos dois acerta):

| Modo | Só `rrf` acerta | Só o outro acerta | p (McNemar exato) |
| --- | ---: | ---: | ---: |
| `vector` | 5 | 0 | 0,062 |
| `lexical` | 6 | 1 | 0,125 |
| `hybrid` | 4 | 0 | 0,125 |
| `hybrid_rerank` | 6 | 2 | 0,289 |

Por norma, modo `rrf`:

| Norma | Perguntas | Acertos | Hit@5 | IC 95% | MRR |
| --- | ---: | ---: | ---: | :---: | ---: |
| CDC | 9 | 9 | 1,000 | 0,70 a 1,00 | 0,944 |
| CLT | 3 | 3 | 1,000 | 0,44 a 1,00 | 0,833 |
| LGPD | 12 | 9 | 0,750 | 0,47 a 0,91 | 0,535 |
| Marco Civil da Internet | 6 | 6 | 1,000 | 0,61 a 1,00 | 0,722 |

Por estilo, modo `rrf`:

| Estilo | Perguntas | Acertos | Hit@5 | IC 95% | MRR |
| --- | ---: | ---: | ---: | :---: | ---: |
| coloquial | 16 | 13 | 0,812 | 0,57 a 0,93 | 0,557 |
| lei | 14 | 14 | 1,000 | 0,78 a 1,00 | 0,917 |

Posição do primeiro trecho do artigo certo, modo `rrf`: 1ª em 18, 2ª a 5ª em 9, fora dos 5 em 3.

Erros do modo `rrf`: 3 (norma certa, artigo errado: 3). 1 deles nenhum dos cinco modos acerta.

| Pergunta | Esperado | Veio (artigos, em ordem) | Tipo |
| --- | --- | --- | --- |
| `n02` Se eu guardo os contatos dos meus amigos no celular só para uso pessoal, a lei de proteção de dados vale para mim? | lgpd-art-4 | lgpd-art-26, mci-art-7, lgpd-art-27, lgpd-art-11, lgpd-art-33 | norma certa, artigo errado |
| `n06` Posso ser prejudicado por ter pedido para ver os meus dados? | lgpd-art-21 | lgpd-art-19, lgpd-art-5, lgpd-art-4, lgpd-art-44, cdc-art-13 | norma certa, artigo errado |
| `n12` Quanto tempo depois de publicada a lei de proteção de dados passou a valer? | lgpd-art-65 | lgpd-art-34, cdc-art-69, lgpd-art-7, cdc-art-72, mci-art-11 | norma certa, artigo errado (todos os modos erram) |

## Recusa (limiar de similaridade 0,36, margem de tema -0,12, modo `rrf`)

| Grupo | Perguntas | Taxa de recusa |
| --- | ---: | ---: |
| fora do corpus: juridica_fora | 10 | 0,700 |
| fora do corpus: sem_relacao | 10 | 1,000 |
| fora do corpus: teste_sem_relacao | 10 | 1,000 |
| fora do corpus: teste_juridica_fora | 60 | 0,333 |
| dentro do corpus: original (recusa indevida) | 50 | 0,000 |
| dentro do corpus: parafraseado (recusa indevida) | 50 | 0,000 |
| dentro do corpus: novas (recusa indevida) | 30 | 0,000 |
| dentro do corpus: teste_dentro (recusa indevida) | 40 | 0,125 |

Os grupos `teste_` vêm de `data/eval/recusa_teste.json`, separado das perguntas usadas para escolher a margem.

_Fidelidade e relevância são sobreposição de termos, sem LLM juiz. Com o LLM mock a resposta é copiada do contexto, então a fidelidade vale 1 por construção._
