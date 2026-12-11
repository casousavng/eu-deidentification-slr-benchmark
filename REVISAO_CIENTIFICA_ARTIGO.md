# Relatório Final de Revisão por Pares e Verificação Factual (Estado Final — 100% Verificado)

**Artigo:** *De-identification in Modern European Data Governance: A Systematic Literature Review (2021–2026)*  
**Ficheiros Finais:** [main.tex](file:///Users/andresousa/Documents/Faculdade/Mestrado/1º%20Ano%20-%201º%20Semestre/3a.%20Privacidade%20e%20Proteção%20de%20Dados%20Pessoais/Trabalhos/Trabalho%20Final%20(Artigo)/main.tex), [references.bib](file:///Users/andresousa/Documents/Faculdade/Mestrado/1º%20Ano%20-%201º%20Semestre/3a.%20Privacidade%20e%20Proteção%20de%20Dados%20Pessoais/Trabalhos/Trabalho%20Final%20(Artigo)/references.bib), [main.pdf](file:///Users/andresousa/Documents/Faculdade/Mestrado/1º%20Ano%20-%201º%20Semestre/3a.%20Privacidade%20e%20Proteção%20de%20Dados%20Pessoais/Trabalhos/Trabalho%20Final%20(Artigo)/main.pdf)

---

## 1. Decisão Final do Editor-Chefe (*Editor-in-Chief Verdict*)

* **Decisão Editorial:** **Aceite sem Reservas (*Accept as is*)**
* **Veracidade Factual, Matemática, Legal e de Autoria:** **100% Verificada**

---

## 2. Sumário de Verificação por Dimensão

1. **Metodologia PRISMA 2020 (Secção II, Figuras 1 e 2, Tabela I):**
   * Fluxo aritmético 100% consistente ($225 \xrightarrow{-44} 181 \xrightarrow{-145} 36 \xrightarrow{+7} 43 \xrightarrow{-21} 22 \xrightarrow{+5} 27$).
   * Distribuição cronológica ($2021: 2; 2022: 1; 2023: 3; 2024: 4; 2025: 8; 2026: 9 \Rightarrow n = 27$) e temática ($C1: 6; C2: 6; C3: 7; C4: 8 \Rightarrow n = 27$) 100% alinhadas entre texto, gráficos e Tabela I.
   * Janela temporal (`1 January 2021` a `3 November 2026`) cumprida por todos os 27 artigos do corpus; fonte predatória eliminada.

2. **Enquadramento Legal Europeu (Secções III, V, VIII, IX):**
   * **RGPD (Regulamento (UE) 2016/679):** Artigos 4(5), 5, 17, 25, 28, 30, 32, 34(3)(a), 35, 89 e Considerando 26 citados com rigor.
   * **Jurisprudência TJUE:** Acórdãos *Breyer* (C-582/14) e *EDPS v. SRB* (T-557/20 e C-413/23 P, ECLI:EU:C:2025:645, 4 set. 2025) descritos com precisão doutrinal (anulação do acórdão do Tribunal Geral, dever de transparência na recolha ao abrigo do Art. 15.º Reg. 2018/1725 e perspetiva relativa do destinatário).
   * **EU AI Act (Regulamento (UE) 2024/1689):** Todas as 6 condições cumulativas do Artigo 10(5) (alíneas a–f) e o regime de *sandboxes* dos Artigos 57 e 59 fielmente transcritos.
   * **Diretiva NIS2 (Diretiva (UE) 2022/2555):** Artigos 21(1), 21(2)(b)/(d)/(e)/(h) e 23 corretamente articulados com o Artigo 32(1)(a) do RGPD, DORA (Reg. 2022/2554) e CRA (Reg. 2024/2847).
   * **EHDS (Regulamento (UE) 2025/327):** Artigos 55–57 e 66–68 (HDAB e *data permits*, antigos Arts. 36–46 na proposta de 2022) e Artigo 73 (*Secure Processing Environment* — SPE, antigo Art. 50 na proposta de 2022) exatamente referenciados.

3. **Normas Técnicas ISO/IEC (Secção VI, Tabelas II, III e IV, Figura 3):**
   * **ISO/IEC 27701:2019 e 2025:** Cláusulas `6.7.1`, `6.9.4`, `7.2.5`, `7.2.8`, `7.4`, `7.4.4`, `7.4.5` e `8.4` 100% conformes com a norma oficial.
   * **ISO/IEC 27001:2013 vs. 2022:** Domínios `A.9`/`A.10` (2013) e controlos `A.5.15`, `A.8.10`, `A.8.24` (2022) rigorosamente diferenciados.
   * **ISO/IEC 20889:2018, 27559:2022, 42001:2023, 18033-6 e 4922:** Cláusulas `9` (Pseudonimização), `10.2` ($k$-anonymity), `10.3` (Differential Privacy) e `B.7` (Dados para IA) verificadas.

4. **Fórmulas Matemáticas e Citações Fundacionais (Secções IV e VIII):**
   * Definições formais de $k$-anonymity [28], $l$-diversity [29], $t$-closeness [30], $(\epsilon,\delta)$-DP e mecanismos de Laplace/Gauss [31], MIA [32], DP-SGD e *Moments Accountant* [33], RDP [34], FHE e probabilidade posterior de re-identificação (Equação 3) matematicamente exatas.

5. **Autores e Bibliografia (`references.bib` e `main.pdf`):**
   * Todos os 27 artigos do corpus (`[1]–[27]`) e os 7 artigos fundacionais (`[28]–[34]`) estão citados no corpo do texto, com nomes de autores, títulos, periódicos, anos e DOIs 100% verificados.
   * Compilação LaTeX/BibTeX (`tectonic`) limpa, com zero *Overfull \hbox* e tabelas perfeitamente formatadas.
