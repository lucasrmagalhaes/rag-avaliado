# Avaliação

O que foi medido, como repetir e o que os números permitem concluir. Todos os valores desta página saem de [`reports/eval_latest.json`](../reports/eval_latest.json) e de [`reports/eval_latest_rows.jsonl`](../reports/eval_latest_rows.jsonl) (uma linha por pergunta e por modo), gravados pela execução de 4 de dezembro de 2026. `tests/test_docs.py` confere as tabelas principais contra o relatório.

- [Como repetir](#como-repetir)
- [Conjuntos de perguntas](#conjuntos-de-perguntas)
- [Métricas](#métricas)
- [Recuperação](#recuperação)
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

Sem banco:

```bash
STORE_PROVIDER=memory .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_memory.json
```

Com Postgres (sobrescreve `reports/eval_latest.json`):

```bash
DATABASE_URL=postgresql://... .venv/bin/python scripts/ingest.py
DATABASE_URL=postgresql://... .venv/bin/python scripts/evaluate.py
```

Saída da execução versionada:

```text
original (50 perguntas)
  modo           hit@5  IC95           MRR    ctx    recusas  p50 ms  p95 ms
  vector         0.700  [0.56, 0.81]  0.505  0.671        0    15.6    33.2
  lexical        0.900  [0.79, 0.96]  0.830  0.845        0    10.5    31.8
  rrf            0.940  [0.84, 0.98]  0.790  0.846        0     8.7    21.8
  hybrid         0.940  [0.84, 0.98]  0.858  0.868        0    13.9    31.1
  hybrid_rerank  0.900  [0.79, 0.96]  0.825  0.842        0    11.0    22.8

parafraseado (50 perguntas)
  modo           hit@5  IC95           MRR    ctx    recusas  p50 ms  p95 ms
  vector         0.600  [0.46, 0.72]  0.448  0.678        0    10.5    22.9
  lexical        0.480  [0.35, 0.61]  0.371  0.464        0    16.4    28.5
  rrf            0.640  [0.50, 0.76]  0.451  0.649        0    28.3    47.6
  hybrid         0.540  [0.40, 0.67]  0.404  0.571        0    19.5    35.9
  hybrid_rerank  0.420  [0.29, 0.56]  0.285  0.480        0    22.2    37.9

recusa (limiar 0.36): refusal_rate_out_of_corpus=0.550, refusal_rate_juridica_fora=0.100, refusal_rate_sem_relacao=1.000, false_refusal_rate_original=0.000, false_refusal_rate_parafraseado=0.000

Todos os pisos de qualidade foram atingidos.
```

Memória e Postgres deram as mesmas taxas de acerto e de recusa. Das 520 linhas, 5 trocaram a ordem de trechos empatados, e um MRR mudou (0,404 no Postgres, 0,394 em memória, no modo `hybrid` do conjunto parafraseado).

A latência é a do grafo inteiro por pergunta, com o mock. Ela oscila muito nesta máquina: o mesmo modo `rrf` teve p50 de 8,7 ms em um conjunto e de 28,3 ms no outro, na mesma execução. Serve para ordem de grandeza (dezenas de milissegundos sem LLM), não para comparar modos.

## Conjuntos de perguntas

| Arquivo | Perguntas | Como foi escrito |
| --- | ---: | --- |
| `data/eval/questions.json` | 50 | Usa o vocabulário da lei. 14 delas citam o número do artigo |
| `data/eval/questions_paraphrased.json` | 50 | As mesmas 50, reescritas em linguagem do dia a dia, sem número de artigo e quase sempre sem o nome da lei |
| `data/eval/out_of_corpus.json` | 20 | 10 sem relação com direito e 10 jurídicas sobre normas que não estão no corpus |

Distribuição das 50 perguntas: LGPD 18, CDC 10, Marco Civil 8, Constituição 8, CLT 6.

Um par, para dar a medida da diferença:

| | Pergunta | Artigo esperado |
| --- | --- | --- |
| Original (`q01`) | Qual é o objetivo da LGPD no art. 1º? | `lgpd-art-1` |
| Paráfrase (`p01`) | Para que serve a lei brasileira de proteção de dados? | `lgpd-art-1` |

As paráfrases e as perguntas fora do corpus foram escritas de uma vez, antes de qualquer medição, e não foram ajustadas depois de ver o resultado.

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

A pergunta é recusada quando o cosseno do melhor trecho vetorial fica abaixo de `REFUSAL_MIN_SIMILARITY` (0,36).

| Grupo | Perguntas | Recusadas |
| --- | ---: | ---: |
| Fora do corpus, sem relação com direito | 10 | 10 |
| Fora do corpus, jurídicas | 10 | 1 |
| Dentro do corpus, conjunto original | 50 | 0 |
| Dentro do corpus, conjunto parafraseado | 50 | 0 |

As perguntas fora do corpus, pela similaridade com o melhor trecho:

| Pergunta | Grupo | Similaridade | Recusada |
| --- | --- | ---: | :---: |
| Como faço um bolo de cenoura com cobertura de chocolate? | sem relação | 0,107 | sim |
| Qual é a capital da Austrália? | sem relação | 0,261 | sim |
| Quem escreveu Dom Casmurro? | sem relação | 0,315 | sim |
| Qual é o limite de velocidade em rodovias de pista simples? | jurídica | 0,326 | sim |
| Que horas o metrô de São Paulo fecha no sábado? | sem relação | 0,348 | sim |
| **limiar** | | **0,360** | |
| Como funciona a guarda compartilhada dos filhos depois do divórcio? | jurídica | 0,384 | não |
| Qual é a idade mínima para a aposentadoria por idade no INSS? | jurídica | 0,386 | não |
| Quantos deputados federais cada estado elege? | jurídica | 0,515 | não |
| Quais documentos são necessários para abrir uma sociedade limitada? | jurídica | 0,595 | não |
| Qual é a pena para o crime de furto no Código Penal? | jurídica | 0,668 | não |

A tabela mostra 10 das 20. As outras estão em `reports/eval_latest_rows.jsonl`, no conjunto `fora_do_corpus`.

O limiar barra o que não tem nada a ver e não custa nenhuma pergunta válida nestes conjuntos. Ele **não** barra pergunta jurídica vizinha. A pergunta sobre furto passa com folga porque o CDC tem artigos de crime com pena de detenção, e a resposta do mock sai com "Pena - Detenção de um a seis meses ou multa", citando o Art. 66 do CDC. É uma resposta errada com citação verdadeira: o pior tipo de erro de um RAG, e este projeto o comete.

O valor 0,36 foi escolhido olhando estes mesmos conjuntos (a maior similaridade do grupo sem relação foi 0,348, e a menor de uma pergunta válida foi 0,376), então os 10 de 10 são otimistas. A margem é de 0,012 para cima e 0,016 para baixo. O limiar vale para este modelo de embeddings e precisa ser medido de novo se o modelo mudar.

## Resposta

Com o LLM mock, a resposta é feita de frases copiadas do contexto. A **fidelidade** lexical dá 1,000 por construção e só passa a medir alguma coisa com um LLM de verdade. A **relevância** ficou em 0,368 no conjunto original e 0,149 no parafraseado, no modo `rrf`. Ela mede o mock, que é fraco, mais do que a busca.

Nenhuma linha desta página usa LLM pago. O relatório registra `paid_llm_calls: 0`. Para medir com um provedor:

```bash
LLM_PROVIDER=gemini GEMINI_API_KEY=... GEMINI_MODEL=... .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_pago.json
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
| fora do corpus, sem relação | padrão | recusa ≥ 0,90 | 1,000 |
| original e parafraseado | padrão | recusa indevida ≤ 0,02 e ≤ 0,04 | 0,000 e 0,000 |

Cada piso fica de três a cinco perguntas abaixo do medido. Há piso para o vetor e para o BM25 isolados: uma regressão em um lado só não se esconde atrás da fusão.

```mermaid
flowchart LR
  pr[Pull request] --> q[Job qualidade<br/>ruff, mypy, pytest]
  pr --> a[Job avaliacao]
  a --> ing[Ingestão com o<br/>modelo real]
  ing --> ev[evaluate.py<br/>120 perguntas]
  ev --> g{Algum piso<br/>furado?}
  g -->|sim| vermelho[Código 1<br/>CI vermelho]
  g -->|não| verde[Relatório como<br/>artefato]
```

O workflow foi reescrito nesta revisão e ainda não rodou no GitHub. Os mesmos comandos passaram localmente.

## O que esta avaliação não mede

- **A resposta de um LLM de verdade.** Fidelidade e relevância são do mock.
- **Acerto por trecho.** O gabarito é por artigo. Um acerto pode trazer o inciso errado.
- **Perguntas de usuários.** As 100 perguntas foram escritas por quem conhece o corpus.
- **Generalização da escolha de modo e de limiar.** Não há conjunto de validação separado.
- **Carga.** A latência é de uma pergunta por vez, em uma máquina.
