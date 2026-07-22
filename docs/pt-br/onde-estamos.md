# Onde estamos — guia de estudo

> Companion em PT-BR. O resto da documentação está em inglês porque acompanha o repositório
> público; este arquivo existe para você entender o que foi construído e por quê.
> Atualizado ao fim da Fase 1.

---

## 1. O problema, em uma frase

Um técnico de manutenção precisa de **um número** — um torque, uma folga, um código de falha — e
ele está na página 213 de um manual de 400 páginas que às vezes é um scan.

Busca por texto falha quando a pergunta é uma paráfrase ("de quanto em quanto tempo troco a
graxa?" não contém a palavra "intervalo"). E um chatbot genérico **inventa** um valor de torque
plausível — o que é pior do que não responder, porque alguém aperta o parafuso.

Este projeto responde **apenas** a partir dos manuais indexados, dizendo de qual documento e de
qual página tirou cada afirmação — e se recusa a responder quando não sabe.

---

## 2. O que é RAG, sem jargão

**RAG = Retrieval-Augmented Generation.** Geração aumentada por recuperação.

A ideia: em vez de perguntar ao modelo "quanto é o torque?" e torcer para ele saber, você
primeiro **busca** os trechos relevantes nos seus documentos, e depois entrega esses trechos
junto com a pergunta. O modelo não precisa lembrar de nada — ele lê o que você deu.

```
pergunta ──► buscar trechos relevantes ──► entregar trechos + pergunta ao modelo ──► resposta
             (isso é o "retrieval")                                                   fundamentada
```

O modelo deixa de ser uma enciclopédia e passa a ser um leitor competente. Essa é a diferença
inteira.

---

## 3. Como o computador "entende" uma pergunta

Esta é a parte que costuma parecer mágica, e não é.

### Embedding: transformar significado em coordenadas

Um **embedding** converte um texto em uma lista de números — no nosso caso, **1536 números**.
Esses números são uma posição num espaço. Textos com significado parecido ficam **próximos**
nesse espaço, mesmo sem compartilhar palavras.

Pense num mapa: "troca de graxa" e "intervalo de lubrificação" caem quase no mesmo ponto, porque
falam da mesma coisa. "Capital da França" cai do outro lado do mapa.

### Busca por similaridade

Quando chega uma pergunta, fazemos o embedding **dela** também, e perguntamos ao banco: *quais
trechos estão mais perto deste ponto?* Isso é a busca vetorial. O `pgvector` é a extensão do
PostgreSQL que sabe fazer essa conta rápido.

A medida de proximidade é a **similaridade de cosseno**: um número entre 0 e 1, onde 1 é
"idêntico em significado" e 0 é "nada a ver".

### Por que dividimos os manuais em pedaços (*chunks*)

Não dá para transformar um manual de 400 páginas em um único ponto no mapa — o significado fica
diluído até virar nada. Então quebramos em pedaços de ~700 tokens e cada pedaço vira seu próprio
ponto.

**Regra que adotamos: um chunk nunca atravessa a fronteira de uma página.** Custa um pouco de
contexto, mas garante que toda citação aponte para **uma** página exata. Como citação por página
é o diferencial do projeto, a troca vale a pena.

---

## 4. As peças que construímos

```
PDF ──► extrair texto ──► limpar ──► dividir em chunks ──► embedding ──► PostgreSQL + pgvector
                                                                                    │
pergunta ──► embedding ──► buscar os 5 mais próximos ────────────────────────────────┘
                                    │
                                    ├── nota muito baixa? ──► recusa, sem chamar o modelo
                                    │
                                    └── nota boa ──► Claude lê os trechos ──► resposta + citações
```

| Arquivo | O que faz |
|---|---|
| `ingestion/extract.py` | Lê o PDF página a página. Se a página não tem texto (é um scan), marca para OCR |
| `ingestion/chunk.py` | Divide em pedaços de ~700 tokens, sem cruzar página |
| `app/rag/embed.py` | Texto → 1536 números (via OpenAI) |
| `ingestion/store.py` | Grava no banco em lotes |
| `app/rag/retrieve.py` | Busca os trechos mais próximos da pergunta |
| `app/rag/generate.py` | Manda os trechos + pergunta ao Claude |
| `app/rag/citations.py` | Traduz as citações da API de volta para arquivo + página |

---

## 5. O que testamos, e por que testar isso

**90 testes** hoje: 79 que rodam sozinhos e 11 que conversam com o banco de verdade.

Testar aqui não é burocracia — é o que separa "parece que funciona" de "funciona". Três exemplos
do que os testes cobrem e o motivo:

**Que um chunk nunca cruza página.** Se cruzar, a citação vira "páginas 41–42" e a promessa
central do projeto some. É uma regra que ninguém percebe quebrada só olhando a resposta.

**Que a matemática da busca está certa.** Nos testes de integração eu inseri vetores construídos
à mão, com ângulos conhecidos entre eles. As similaridades esperadas são conta exata:

```
consulta = A   →   A: 1.000000    C: 0.707107    B: 0.000000
```

Se isso falhar, o problema é o banco ou a query — não "o modelo mudou de humor".

**Que uma pergunta fora do corpus é recusada.** É o teste que mais importa, e volto nele no item 7.

---

## 6. O resultado de hoje

O pipeline inteiro rodou de ponta a ponta:

```
P: Qual o torque dos parafusos do acoplamento?
   → "Apply a torque of 45 N.m to the coupling bolts following a cross pattern."
   → synthetic_manual.pdf p.2 [6.3 Coupling assembly] — similaridade 0,727 — 2,4 s

P: De quanto em quanto tempo trocar a graxa em serviço contínuo?
   → "Under continuous duty, replace the bearing grease every 4000 operating hours."
   → synthetic_manual.pdf p.4 [7.1 Lubrication] — similaridade 0,774 — 2,6 s
```

Repare que a segunda pergunta não usa as palavras do manual ("de quanto em quanto tempo" vs.
"every 4000 operating hours"). Busca por palavra-chave erraria. A busca por significado acertou.

**Custo medido: ~US$ 0,005 por pergunta respondida.** Meio centavo de dólar.

---

## 7. O resultado mais importante é a recusa

```
P: Qual é a capital da França?
   → NOT_FOUND_IN_MANUALS
   → similaridade 0,0125 contra o piso de 0,35
   → 806 ms — 0 tokens gastos — o modelo nunca foi chamado
```

Isso merece atenção porque é onde está a engenharia de verdade.

A pergunta nem chegou ao Claude. O trecho mais parecido do corpus tinha similaridade **0,0125** —
ou seja, nada no manual tem a ver com a pergunta. Como isso ficou abaixo do nosso piso de
**0,35**, o sistema recusou sozinho, na camada de busca.

**Por que isso é melhor do que pedir ao modelo para recusar:**

| Recusa por *prompt* | Recusa por *piso de nota* |
|---|---|
| "Por favor, não invente" — o modelo pode desobedecer | Determinística: é uma comparação numérica |
| Paga uma chamada de API para dizer "não sei" | Custa zero |
| Difícil de testar | Testável e reprodutível |

Tem uma terceira camada também: se o modelo responder algo afirmativo **sem nenhuma citação**, o
código rebaixa isso para recusa. Uma afirmação que não conseguimos amarrar ao texto de origem é
exatamente o que este projeto existe para evitar.

---

## 8. Por que as citações aqui são diferentes

Este é o ponto que vale você entender bem, porque é o que diferencia o projeto de um tutorial.

**O jeito comum:** pedir no prompt "cite documento e página". O modelo **escreve** a citação. Mas
um modelo que alucina conteúdo também alucina número de página — e você não tem como conferir.

**O que fizemos:** a API do Claude tem um recurso de citações nativas. Você marca os documentos
que enviou, e a resposta volta indicando **quais trechos exatos** ela usou, com índices. A
citação deixa de ser texto gerado e passa a ser uma **referência resolvida pela API** ao material
que você mesmo forneceu.

Consequência prática: dá para escrever um teste que confirma que toda citação aponta para um
trecho que realmente estava na busca. Com citação escrita pelo modelo, isso é impossível.

Descobri testando (não lendo a documentação) que a **granularidade depende de como você envia o
texto**: mandando o chunk inteiro como um bloco, a citação volta com o chunk inteiro; mandando
uma frase por bloco, volta a frase exata. Custou meio centavo descobrir e mudou o desenho.

---

## 9. A lição prática do dia

Quatro bugs apareceram hoje, e **nenhum** deles seria encontrado lendo o código:

1. O CLI gerava embeddings **antes** de checar se o arquivo já tinha sido indexado — pagava de
   novo a cada reprocessamento.
2. O texto vinha com as quebras de linha do PDF no meio das frases, sujando as citações.
3. Ao corrigir isso, os títulos de seção sumiram (a limpeza colava o título no parágrafo).
4. As citações ainda começavam com o título da seção.

Cada correção só apareceu porque **rodamos** o pipeline com um PDF de verdade e olhamos a saída.
Essa é a diferença entre código que compila e código que funciona.

---

## 10. O que falta

| Falta | Depende de |
|---|---|
| Um manual real em `data/raw/` | **Você** — precisa ser documento real, não inventado |
| OCR para páginas escaneadas | Instalar o Tesseract |
| Endpoints `/documents` | Nada, posso fazer |
| Fallback para OpenAI se a Anthropic falhar | Nada, posso fazer |
| Conjunto de avaliação + métricas | Um manual real |
| Interface web (Next.js) | A API estar completa |
| Publicar | Tudo acima |

> **Por que o manual precisa ser real:** o projeto se vende como "responde sobre documentação
> industrial real". Demonstrá-lo num manual inventado por uma IA contradiz a própria proposta. E
> manuais reais têm as bagunças que tornam o projeto interessante — colunas, tabelas, páginas
> escaneadas. O PDF sintético que gerei serve como *fixture* de teste, não como corpus da demo.

---

## Glossário

| Termo | Significado prático |
|---|---|
| **Embedding** | Lista de 1536 números que representa o significado de um texto |
| **Vetor** | A mesma lista, vista como um ponto num espaço |
| **Similaridade de cosseno** | Quão próximos dois pontos estão. 1 = igual, 0 = nada a ver |
| **Chunk** | Pedaço de ~700 tokens de um documento; a unidade que a busca retorna |
| **Token** | Fatia de texto que o modelo conta. ~4 caracteres em inglês |
| **pgvector** | Extensão do PostgreSQL que armazena vetores e busca por proximidade |
| **HNSW** | Tipo de índice que torna a busca por proximidade rápida |
| **top-k** | Quantos trechos trazemos da busca (usamos 5) |
| **Piso de nota** | Similaridade mínima para valer a pena chamar o modelo (0,35) |
| **Lockfile** | Arquivo que fixa a versão exata de cada dependência |
| **Fixture** | Dado de teste controlado, com resultado conhecido |
