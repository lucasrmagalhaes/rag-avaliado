# Avaliação

O que foi medido, como repetir e o que os números permitem concluir. Todos os valores desta página saem de [`reports/eval_latest.json`](../reports/eval_latest.json) e de [`reports/eval_latest_rows.jsonl`](../reports/eval_latest_rows.jsonl) (uma linha por pergunta e por modo), gravados pela execução de 31 de dezembro de 2026. Ela repetiu, com os mesmos números de busca, a execução de 24 de dezembro, e acrescentou a recusa por tema e o teste separado dela. `tests/test_docs.py` confere as tabelas principais contra o relatório.

O mesmo script gera [`reports/eval_latest.md`](../reports/eval_latest.md), um resumo legível com fatias por norma e por estilo, comparação pareada entre modos e a lista de erros. A versão sem banco fica em [`reports/eval_mock.md`](../reports/eval_mock.md).

- [Como repetir](#como-repetir)
- [Conjuntos de perguntas](#conjuntos-de-perguntas)
- [Métricas](#métricas)
- [Recuperação](#recuperação)
- [Artigos novos](#artigos-novos)
- [Comparação pareada](#comparação-pareada)
- [Onde o modo padrão erra](#onde-o-modo-padrão-erra)
- [Sensibilidade ao prior léxico](#sensibilidade-ao-prior-léxico)
- [O que foi testado e não entrou](#o-que-foi-testado-e-não-entrou)
- [Recusa](#recusa)
- [Resposta](#resposta)
- [Pisos de qualidade no CI](#pisos-de-qualidade-no-ci)
- [O que esta avaliação não mede](#o-que-esta-avaliação-não-mede)

## Como repetir

Condições da execução versionada:

- Postgres 16.2 com pgvector 0.6.2, Python 3.12, CPU.
- Embeddings: `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensões, ONNX via fastembed).
- LLM: `mock`. Nenhuma chamada paga.
- 451 trechos, k = 5.

Sem banco e sem chave, regenerando o relatório versionado em memória (`reports/eval_mock.json`, `.md` e `_rows.jsonl`):

```bash
make eval-mock
# ou, sem make:
STORE_PROVIDER=memory LLM_PROVIDER=mock .venv/bin/python scripts/evaluate.py --report reports/eval_mock.json
```

Para conferir se uma execução nova reproduz o relatório versionado, como o CI faz:

```bash
STORE_PROVIDER=memory LLM_PROVIDER=mock .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_mock.json
.venv/bin/python scripts/compare_reports.py reports/eval_mock.json reports/tmp/eval_mock.json
```

Duas execuções seguidas em memória, na mesma máquina, deram as 670 linhas por pergunta idênticas (fora a latência). Em outra CPU, o ponto flutuante dos embeddings pode trocar a ordem de dois trechos quase empatados, por isso a comparação tolera uma pergunta de diferença por modo e 0,02 no MRR.

Com Postgres (sobrescreve `reports/eval_latest.json`):

```bash
DATABASE_URL=postgresql://... .venv/bin/python scripts/ingest.py
DATABASE_URL=postgresql://... .venv/bin/python scripts/evaluate.py
```

Saída da execução versionada:

```text
original (50 perguntas)
  modo           hit@5  IC95           MRR    ctx    recusas  p50 ms  p95 ms
  vector         0.700  [0.56, 0.81]  0.505  0.671        0    16.2    74.4
  lexical        0.900  [0.79, 0.96]  0.830  0.845        0    14.7    24.0
  rrf            0.940  [0.84, 0.98]  0.790  0.846        0    16.2    25.6
  hybrid         0.940  [0.84, 0.98]  0.858  0.868        0    18.3    57.9
  hybrid_rerank  0.900  [0.79, 0.96]  0.825  0.842        0    18.6    35.9

parafraseado (50 perguntas)
  modo           hit@5  IC95           MRR    ctx    recusas  p50 ms  p95 ms
  vector         0.600  [0.46, 0.72]  0.448  0.678        0    15.6    26.8
  lexical        0.480  [0.35, 0.61]  0.371  0.464        0    16.9    26.4
  rrf            0.640  [0.50, 0.76]  0.451  0.649        0    18.3    31.3
  hybrid         0.540  [0.40, 0.67]  0.404  0.571        0    19.2    42.0
  hybrid_rerank  0.420  [0.29, 0.56]  0.285  0.480        0    26.3    45.0

novas (30 perguntas)
  modo           hit@5  IC95           MRR    ctx    recusas  p50 ms  p95 ms
  vector         0.733  [0.56, 0.86]  0.633  0.763        0    25.8    40.8
  lexical        0.733  [0.56, 0.86]  0.619  0.706        0    20.7    36.0
  rrf            0.900  [0.74, 0.97]  0.725  0.858        0    14.1    18.5
  hybrid         0.767  [0.59, 0.88]  0.667  0.740        0    16.8    75.4
  hybrid_rerank  0.767  [0.59, 0.88]  0.582  0.714        0    19.2    55.2

recusa (limiar 0.36): refusal_rate_out_of_corpus=0.850, refusal_rate_juridica_fora=0.700, refusal_rate_sem_relacao=1.000, false_refusal_rate_original=0.000, false_refusal_rate_parafraseado=0.000, false_refusal_rate_novas=0.000, refusal_rate_teste_sem_relacao=1.000, refusal_rate_teste_juridica_fora=0.333, false_refusal_rate_teste_dentro=0.125

Todos os pisos de qualidade foram atingidos.
```

Memória e Postgres deram as mesmas taxas de acerto e de recusa nos três conjuntos. Das 670 linhas, 5 trocaram a ordem de trechos empatados, e um MRR mudou (0,404 no Postgres, 0,394 em memória, no modo `hybrid` do conjunto parafraseado).

A latência é a do grafo inteiro por pergunta, com o mock. Ela oscila muito nesta máquina: na execução de 4 de dezembro, o mesmo modo `rrf` teve p50 de 8,7 ms em um conjunto e de 28,3 ms no outro. Serve para ordem de grandeza (dezenas de milissegundos sem LLM), não para comparar modos.

## Conjuntos de perguntas

| Arquivo | Perguntas | Como foi escrito |
| --- | ---: | --- |
| `data/eval/questions.json` | 50 | Usa o vocabulário da lei. 14 delas citam o número do artigo |
| `data/eval/questions_paraphrased.json` | 50 | As mesmas 50, reescritas em linguagem do dia a dia, sem número de artigo e quase sempre sem o nome da lei |
| `data/eval/questions_novas.json` | 30 | Perguntas novas sobre 30 artigos que nenhuma das outras 100 cobre. 14 no vocabulário da lei e 16 em linguagem comum, sem número de artigo |
| `data/eval/out_of_corpus.json` | 20 | 10 sem relação com direito e 10 jurídicas sobre normas que não estão no corpus |
| `data/eval/recusa_ajuste.json` | 85 | Só para escolher a margem da recusa: 36 jurídicas de fora, 10 sem relação e 39 de dentro. Não entra em nenhuma nota |
| `data/eval/recusa_teste.json` | 110 | Só para a nota da recusa: 60 jurídicas de fora, 10 sem relação e 40 de dentro. Quatro ramos do direito aparecem só aqui |

Distribuição das 50 perguntas: LGPD 18, CDC 10, Marco Civil 8, Constituição 8, CLT 6.

Um par, para dar a medida da diferença:

| | Pergunta | Artigo esperado |
| --- | --- | --- |
| Original (`q01`) | Qual é o objetivo da LGPD no art. 1º? | `lgpd-art-1` |
| Paráfrase (`p01`) | Para que serve a lei brasileira de proteção de dados? | `lgpd-art-1` |

As paráfrases e as perguntas fora do corpus foram escritas de uma vez, antes de qualquer medição, e não foram ajustadas depois de ver o resultado. O conjunto de artigos novos foi escrito em 24 de dezembro, também de uma vez e antes de ser medido, e nenhum parâmetro da busca mudou depois. Ele testa se a busca generaliza para artigos sobre os quais ninguém olhou, mas foi escrito por quem já conhecia os erros dos outros conjuntos.

## Métricas

| Métrica | Definição | Onde é calculada |
| --- | --- | --- |
| Hit@5 | O artigo esperado aparece entre os 5 trechos recuperados | `app/metrics.py` |
| IC 95% | Intervalo de Wilson do Hit@5 | `wilson_interval` |
| MRR | 1 dividido pela posição do primeiro trecho do artigo certo. Zero se ele não aparece | `app/metrics.py` |
| Cobertura | Fração dos termos da resposta do gabarito que aparece nos 5 trechos, juntos | `context_recall` |
| Fidelidade | Fração dos termos de cada frase da resposta que aparece em algum trecho | lexical, sem juiz |
| Relevância | F1 de termos entre a resposta e a resposta do gabarito | lexical, sem juiz |

Cada pergunta tem um artigo esperado, então recall@5 é igual a hit@5 e não ganhou coluna.

## Recuperação

Conjunto original:

| Modo | Hit@5 | IC 95% | MRR | Cobertura |
| --- | ---: | :---: | ---: | ---: |
| `vector` | 0,700 | 0,56 a 0,81 | 0,505 | 0,671 |
| `lexical` | 0,900 | 0,79 a 0,96 | 0,830 | 0,845 |
| **`rrf`** (padrão) | **0,940** | 0,84 a 0,98 | 0,790 | 0,846 |
| `hybrid` | **0,940** | 0,84 a 0,98 | **0,858** | **0,868** |
| `hybrid_rerank` | 0,900 | 0,79 a 0,96 | 0,825 | 0,842 |

Conjunto parafraseado:

| Modo | Hit@5 | IC 95% | MRR | Cobertura |
| --- | ---: | :---: | ---: | ---: |
| `vector` | 0,600 | 0,46 a 0,72 | 0,448 | **0,678** |
| `lexical` | 0,480 | 0,35 a 0,61 | 0,371 | 0,464 |
| **`rrf`** (padrão) | **0,640** | 0,50 a 0,76 | **0,451** | 0,649 |
| `hybrid` | 0,540 | 0,40 a 0,67 | 0,404 | 0,571 |
| `hybrid_rerank` | 0,420 | 0,29 a 0,56 | 0,285 | 0,480 |

O que as tabelas dizem:

1. **O conjunto original favorece a busca léxica.** As perguntas repetem as palavras da lei. Nas 14 que citam o número do artigo, `lexical` e `rrf` acertam todas, e `vector` acerta 9 (0,643). Nas outras 36: `vector` 0,722, `lexical` 0,861, `rrf` 0,917.
2. **Na paráfrase a ordem inverte.** O vetor (0,600) passa o BM25 (0,480), e todos caem. O 0,940 do conjunto original não descreve o que um usuário real veria.
3. **A fusão é o modo mais estável.** Ela tem o melhor Hit@5 nos dois conjuntos. Pergunta a pergunta, no parafraseado, o `rrf` acerta 10 que o BM25 erra e erra 2 que ele acerta. Contra o vetor a vantagem é pequena: 7 a 5.
4. **O prior léxico e o reranker atrapalham na paráfrase.** O `hybrid` era o modo padrão. Ele empata com o `rrf` em Hit@5 no conjunto original, com MRR e cobertura melhores, e perde no parafraseado: 6 perguntas a 1. O reranker lexical é o pior modo híbrido nos dois conjuntos. Por isso o padrão passou a ser `rrf`.
5. **Com 50 perguntas, os intervalos se sobrepõem.** A diferença entre `rrf` e `hybrid` no parafraseado é uma indicação, não uma prova. Não há conjunto separado de validação: a troca do padrão foi decidida nos mesmos dados em que é reportada.

## Artigos novos

30 perguntas sobre artigos que não aparecem no gabarito dos outros dois conjuntos. Nenhum ajuste foi feito depois desta medição.

| Modo | Hit@5 | IC 95% | MRR | Cobertura |
| --- | ---: | :---: | ---: | ---: |
| `vector` | 0,733 | 0,56 a 0,86 | 0,633 | 0,763 |
| `lexical` | 0,733 | 0,56 a 0,86 | 0,619 | 0,706 |
| **`rrf`** (padrão) | **0,900** | 0,74 a 0,97 | 0,725 | 0,858 |
| `hybrid` | 0,767 | 0,59 a 0,88 | 0,667 | 0,740 |
| `hybrid_rerank` | 0,767 | 0,59 a 0,88 | 0,582 | 0,714 |

Por estilo, no modo `rrf`:

| Estilo | Perguntas | Acertos | Hit@5 | MRR |
| --- | ---: | ---: | ---: | ---: |
| Vocabulário da lei | 14 | 14 | 1,000 | 0,917 |
| Linguagem comum | 16 | 13 | 0,812 | 0,557 |

O que a tabela diz:

1. **A fusão também é o melhor modo em artigos não vistos.** O `rrf` acerta 27 de 30, contra 22 do vetor e 22 do BM25. O número fica entre o original e o parafraseado, o que é esperado de um conjunto que mistura os dois estilos.
2. **O estilo de escrita volta a pesar.** No vocabulário da lei o `rrf` acerta 14 de 14; em linguagem comum, 13 de 16, com MRR de 0,557 contra 0,917. É o mesmo padrão do conjunto parafraseado, em artigos diferentes.
3. **Os 3 erros são da LGPD e todos acham a norma certa.** `n02` esperava lgpd-art-4 e recebeu lgpd-art-26, mci-art-7, lgpd-art-27; `n06` esperava lgpd-art-21 e recebeu lgpd-art-19, lgpd-art-5, lgpd-art-4; `n12` esperava lgpd-art-65 e recebeu lgpd-art-34, cdc-art-69, lgpd-art-7. Em 1 deles nenhum modo acerta: a pergunta sobre a vigência da lei não compartilha palavra nem sentido próximo com "entra em vigor após decorridos 18 meses".
4. **Com 30 perguntas, os intervalos vão de mais ou menos 0,12 a 0,15.** O conjunto serve para acusar que a busca não generaliza, não para ordenar modos com precisão.

## Comparação pareada

Os intervalos de cada modo se sobrepõem, então a pergunta útil é outra: nas perguntas em que só um dos dois modos acerta, quem ganha, e quanto isso pode ser acaso? O relatório traz, para cada conjunto, o teste exato de McNemar do `rrf` contra cada modo.

| Conjunto | Modo | Só `rrf` acerta | Só o outro acerta | p (McNemar exato) |
| --- | --- | ---: | ---: | ---: |
| original | `vector` | 12 | 0 | 0,001 |
| original | `lexical` | 2 | 0 | 0,500 |
| original | `hybrid` | 0 | 0 | 1,000 |
| original | `hybrid_rerank` | 2 | 0 | 0,500 |
| parafraseado | `vector` | 7 | 5 | 0,774 |
| parafraseado | `lexical` | 10 | 2 | 0,039 |
| parafraseado | `hybrid` | 6 | 1 | 0,125 |
| parafraseado | `hybrid_rerank` | 13 | 2 | 0,007 |
| novas | `vector` | 5 | 0 | 0,062 |
| novas | `lexical` | 6 | 1 | 0,125 |
| novas | `hybrid` | 4 | 0 | 0,125 |
| novas | `hybrid_rerank` | 6 | 2 | 0,289 |

Com p abaixo de 0,05 ficam só as vantagens do `rrf` sobre o vetor no original, sobre o BM25 e o `hybrid_rerank` no parafraseado. A troca do padrão de `hybrid` para `rrf` se apoia em 6 perguntas contra 1 no parafraseado (p = 0,125) e 4 contra 0 no conjunto novo (p = 0,125). As duas medições apontam para o mesmo lado, e nenhuma sozinha é significativa a 5%.

O MRR também ganhou intervalo, por bootstrap com semente fixa (2000 reamostragens), no relatório. O do `rrf` no original vai de 0,69 a 0,88.

## Onde o modo padrão erra

Acertos do modo `rrf` por norma:

| Norma | Perguntas | Original | Parafraseado |
| --- | ---: | ---: | ---: |
| LGPD | 18 | 16 | 10 |
| CDC | 10 | 9 | 6 |
| Marco Civil | 8 | 8 | 5 |
| Constituição | 8 | 8 | 7 |
| CLT | 6 | 6 | 4 |
| Total | 50 | 47 | 32 |

Posição do primeiro trecho do artigo certo:

| Posição | Original | Parafraseado |
| --- | ---: | ---: |
| 1ª | 34 | 17 |
| 2ª a 5ª | 13 | 15 |
| Fora dos 5 | 3 | 18 |

Os três erros do conjunto original:

| Pergunta | Esperado | O que veio |
| --- | --- | --- |
| `q06` Como a LGPD define consentimento? | Art. 5º | Arts. 7º, 9º, 18 e 8º. Todos falam de consentimento, nenhum define |
| `q11` Como deve ser o consentimento para tratar dado pessoal sensível na LGPD? | Art. 11 | Arts. 9º, 8º, 7º e 14 |
| `q28` Quem é fornecedor segundo o Código de Defesa do Consumidor? | Art. 3º | Arts. 34, 51, 24 e 10 |

O padrão nos três é o mesmo: a palavra da pergunta ("consentimento", "fornecedor") aparece em dezenas de artigos, e o artigo que a define perde para os que a usam. É um limite conhecido de busca por similaridade em texto de lei, e um reranker que leia pergunta e trecho juntos é a correção usual. Ele está em [próximos passos](../README.md#próximos-passos).

Dois erros do conjunto parafraseado, para dar a medida:

| Pergunta | Esperado | O que veio |
| --- | --- | --- |
| `p17` Houve um vazamento de dados na empresa. Quem ela é obrigada a avisar? | LGPD, Art. 48 | Marco Civil Art. 12, LGPD Arts. 18 e 43, CDC Art. 26, Constituição Art. 5º |
| `p34` A loja pode me obrigar a levar um segundo item para vender o que eu quero? | CDC, Art. 39 | CDC Arts. 13, 49, 18 e 35, Marco Civil Art. 15 |

A lei diz "incidente de segurança" e "condicionar o fornecimento de produto". A pergunta diz "vazamento" e "obrigar a levar um segundo item". O BM25 não tem como ligar os dois, e o modelo de embeddings pequeno liga só em parte.

Há um erro que o Hit@5 **não** mostra: acertar o artigo e errar o trecho. O caso está trabalhado em [ARQUITETURA.md](ARQUITETURA.md#um-exemplo-real-o-empate-que-decide-o-resultado).

## Sensibilidade ao prior léxico

O modo `hybrid` soma ao RRF um prior de até `LEXICAL_PRIOR_ALPHA`, proporcional ao BM25 do trecho. `scripts/sweep_prior.py` mede o efeito do peso (alpha = 0 é o `rrf`):

```bash
DATABASE_URL=postgresql://... .venv/bin/python scripts/sweep_prior.py
```

| alpha | Original: Hit@5 | MRR | Parafraseado: Hit@5 | MRR |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 0,940 | 0,790 | 0,640 | 0,451 |
| 0,002 | 0,940 | 0,842 | 0,520 | 0,412 |
| 0,005 | 0,940 | 0,852 | 0,520 | 0,411 |
| 0,01 | 0,940 | 0,842 | 0,520 | 0,412 |
| 0,0164 | 0,940 | 0,832 | 0,520 | 0,413 |
| 0,03 | 0,940 | 0,848 | 0,540 | 0,401 |
| 0,05 | 0,940 | 0,858 | 0,540 | 0,404 |
| 0,1 | 0,920 | 0,853 | 0,500 | 0,377 |

O salto está entre 0 e 0,002, não no tamanho do prior. O motivo é o desempate: no RRF, um trecho que só o vetor achou na posição 3 empata com um que só o BM25 achou na posição 3. Sem prior, o trecho do vetor vem antes. Qualquer prior, por menor que seja, entrega todos esses empates ao BM25.

Ou seja, o que separa `rrf` de `hybrid` neste corpus é quem ganha o empate, e a escolha certa depende de como o usuário escreve: vocabulário da lei favorece o BM25, linguagem comum favorece o vetor. A linha 0,0164 é 1/61, o valor de RRF de um primeiro lugar: nem um prior desse tamanho recupera o que o desempate tirou.

## O que foi testado e não entrou

| Experimento | Resultado | Como repetir |
| --- | --- | --- |
| Caminho da seção ("Capítulo V > Seção III") no texto indexado de cada trecho | Piorou. `rrf`: 0,940 para 0,920 no original e 0,640 para 0,580 no parafraseado. A recusa de perguntas sem relação caiu de 10 para 8 em 10. Medido em memória | `CHUNK_SECTION_CONTEXT=true STORE_PROVIDER=memory .venv/bin/python scripts/evaluate.py --skip-gate --report reports/tmp/secao.json` |
| Reranker neural (`BAAI/bge-reranker-v2-m3-int8`, via fastembed) | Sem número. Na máquina desta revisão (cerca de 3 GB de RAM livre) o processo foi morto por falta de memória e, com lote de 4, não terminou uma pergunta em 4 minutos | Não está no código |
| Embeddings maiores (`paraphrase-multilingual-mpnet-base-v2`, 768 dimensões) | Sem número, pelo mesmo motivo: a ingestão foi morta por falta de memória | `EMBEDDING_MODEL=... EMBEDDING_DIM=768` e nova ingestão |

Resultado negativo também é resultado: a primeira linha evita que alguém gaste uma tarde na mesma ideia. As duas últimas não são resultado, são uma limitação da máquina, e estão aqui para não parecer que foram esquecidas.

## Recusa

Uma pergunta é recusada por qualquer uma de duas regras:

1. **Limiar.** O cosseno do melhor trecho vetorial fica abaixo de `REFUSAL_MIN_SIMILARITY` (0,36).
2. **Tema.** A margem de tema fica abaixo de `REFUSAL_MIN_TOPIC_MARGIN` (-0,12). A margem é a proximidade do corpus (média entre o melhor trecho e o melhor tema de dentro) menos a similaridade com o tema de fora mais parecido. Os temas estão em [`data/refusal_topics.json`](../data/refusal_topics.json): 24 do corpus e 34 de leis que não estão nele.

A segunda regra existe porque a primeira não separa pergunta jurídica vizinha. A causa é o vocabulário comum: "crime", "pena", "prazo" e "multa" aparecem no corpus, e uma pergunta sobre outra lei fica tão perto dele quanto uma pergunta válida em linguagem do dia a dia. No conjunto de ajuste, as perguntas de dentro vão de 0,38 a 0,86 e as jurídicas de fora vão de 0,31 a 0,69. Nenhum limiar único resolve.

| Grupo | Perguntas | Recusadas | Só limiar |
| --- | ---: | ---: | ---: |
| Fora do corpus, sem relação com direito | 10 | 10 | 10 |
| Fora do corpus, jurídicas | 10 | 7 | 1 |
| Dentro do corpus, conjunto original | 50 | 0 | 0 |
| Dentro do corpus, conjunto parafraseado | 50 | 0 | 0 |
| Dentro do corpus, artigos novos | 30 | 0 | 0 |
| **Teste separado:** jurídicas fora do corpus | 60 | 20 | 8 |
| **Teste separado:** sem relação com direito | 10 | 10 | 10 |
| **Teste separado:** dentro do corpus (recusa indevida) | 40 | 5 | 4 |

A coluna "Só limiar" se repete com:

```bash
REFUSAL_BY_TOPIC=false STORE_PROVIDER=memory .venv/bin/python scripts/evaluate.py --skip-gate --report reports/tmp/so_limiar.json
```

### Como a margem foi escolhida

As 186 perguntas novas foram escritas antes de qualquer medição e divididas por sorteio com semente fixa. Uma do ajuste foi retirada antes de medir o teste, por ser igual a uma do conjunto de artigos novos. `scripts/tune_refusal.py` só lê o ajuste e usa uma regra fixa: média menos 2,33 desvios das perguntas de dentro. Com as 86 perguntas a conta deu -0,12; sem a repetida, dá -0,11. Ficou -0,12, o valor mais cauteloso, que já estava no código quando o teste foi medido. O teste não mudou nenhum parâmetro.

Outras fórmulas foram comparadas no ajuste, com o BM25 e com a fração de palavras da pergunta que aparece no trecho. Com a mesma regra de margem, nenhuma passou de 14 das 36 jurídicas, então ficou a mais simples.

### O que os números dizem

- **O número que vale é 20 de 60** (IC 95% de 0,23 a 0,46), contra 8 de 60 antes (0,07 a 0,24). O 7 de 10 é otimista: essas dez perguntas eram conhecidas quando os temas foram escritos.
- **Duas em cada três perguntas jurídicas de fora ainda passam.** A pergunta sobre furto tem similaridade 0,668 e margem 0,031, porque o CDC tem artigos de crime com pena de detenção. A resposta do mock sai com "Pena - Detenção de um a seis meses ou multa", citando o Art. 66 do CDC. É uma resposta errada com citação verdadeira: o pior tipo de erro de um RAG, e este projeto ainda o comete.
- **Há recusa indevida.** No teste separado, o limiar sozinho recusa 4 de 40 perguntas válidas, todas em linguagem comum sobre consumo ("Até quando posso reclamar de um defeito em um sofá?"). A regra de tema recusa mais uma: "Posso ser obrigado a entrar em uma associação de moradores?". Os três conjuntos antigos não mostravam isso, porque o 0,36 foi escolhido olhando para eles.
- **Ajuste e teste têm o mesmo autor**, que também escreveu os temas, depois de ver o ajuste. O sorteio evita escolher a margem olhando a nota, mas não substitui perguntas de usuários.

O limiar e a margem valem para este modelo de embeddings e precisam ser medidos de novo se ele mudar. Se uma lei entrar no corpus, os temas mudam junto.

## Resposta

Com o LLM mock, a resposta é feita de frases copiadas do contexto. A **fidelidade** lexical dá 1,000 por construção e só passa a medir alguma coisa com um LLM de verdade. A **relevância** ficou em 0,368 no conjunto original e 0,149 no parafraseado, no modo `rrf`. Ela mede o mock, que é fraco, mais do que a busca.

Nenhuma linha desta página usa LLM pago. O relatório registra `paid_llm_calls: 0`. Para medir com um provedor:

```bash
LLM_PROVIDER=gemini GEMINI_API_KEY=... GEMINI_MODEL=... .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_pago.json
LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=... ANTHROPIC_MODEL=claude-sonnet-5-6 .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_pago.json
```

Se a chave faltar, o script cai no mock e grava `fallback_mock: true` no relatório, para que uma execução sem chave não seja lida como medição do provedor.

## Pisos de qualidade no CI

`scripts/evaluate.py` termina com código 1 se algum piso de [`data/eval/thresholds.json`](../data/eval/thresholds.json) não for atingido:

| Conjunto | Modo | Piso | Medido |
| --- | --- | --- | --- |
| original | `rrf` | Hit@5 ≥ 0,86 e MRR ≥ 0,72 | 0,940 e 0,790 |
| original | `vector` | Hit@5 ≥ 0,64 | 0,700 |
| original | `lexical` | Hit@5 ≥ 0,82 | 0,900 |
| parafraseado | `rrf` | Hit@5 ≥ 0,56 | 0,640 |
| parafraseado | `vector` | Hit@5 ≥ 0,50 | 0,600 |
| novas | `rrf` | Hit@5 ≥ 0,80 e MRR ≥ 0,62 | 0,900 e 0,725 |
| novas | `vector` | Hit@5 ≥ 0,63 | 0,733 |
| fora do corpus, sem relação | padrão | recusa ≥ 0,90 | 1,000 |
| teste separado, jurídicas de fora | padrão | recusa ≥ 0,28 | 0,333 |
| teste separado, dentro do corpus | padrão | recusa indevida ≤ 0,15 | 0,125 |
| original, parafraseado e novas | padrão | recusa indevida ≤ 0,02, ≤ 0,04 e ≤ 0,04 | 0,000, 0,000 e 0,000 |

Cada piso fica de três a cinco perguntas abaixo do medido. Há piso para o vetor e para o BM25 isolados: uma regressão em um lado só não se esconde atrás da fusão.

O CI tem dois jobs de avaliação. Um roda contra Postgres, como a execução de referência. O outro roda em memória, confere os mesmos pisos e compara o resultado com o relatório versionado `reports/eval_mock.json` usando `scripts/compare_reports.py`: se o código ou os dados mudarem e o relatório não for regenerado, o CI falha.

```mermaid
flowchart LR
  pr[Pull request] --> q[Job qualidade<br/>ruff, mypy, pytest]
  q --> a[Job avaliacao<br/>Postgres]
  q --> m[Job avaliacao-memoria<br/>sem banco]
  q --> d[Job docker<br/>compose e smoke test]
  a --> ev[evaluate.py<br/>260 perguntas]
  m --> evm[evaluate.py<br/>260 perguntas]
  ev --> g{Algum piso<br/>furado?}
  evm --> g
  evm --> c{Reproduz<br/>eval_mock.json?}
  g -->|sim| vermelho[Código 1<br/>CI vermelho]
  c -->|não| vermelho
  g -->|não| verde[Relatório como<br/>artefato]
  c -->|sim| verde
```

Os quatro jobs rodaram no GitHub [em 24 de dezembro de 2026](https://github.com/lucasrmagalhaes/rag-avaliado/actions/runs/51498876761) e passaram. No job em memória, os 15 valores de Hit@5, MRR e cobertura saíram iguais aos de `reports/eval_mock.json`, nas três casas decimais.

## O que esta avaliação não mede

- **A resposta de um LLM de verdade.** Fidelidade e relevância são do mock.
- **Acerto por trecho.** O gabarito é por artigo. Um acerto pode trazer o inciso errado.
- **Perguntas de usuários.** As 130 perguntas foram escritas por quem conhece o corpus.
- **Generalização da escolha de modo e de limiar.** O conjunto de artigos novos mede se a busca generaliza para artigos não vistos, e o `rrf` continuou à frente nele. Mas o modo e o limiar foram escolhidos antes dele existir, sem um conjunto de validação escrito por outra pessoa. Só a margem de tema da recusa tem ajuste e teste separados.
- **Carga.** A latência é de uma pergunta por vez, em uma máquina.
