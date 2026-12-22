# Robot IFC

Aplicativo Streamlit para converter barras do Autodesk Robot em pacotes de barras para Revit 2024, IFC4 ou IFC2x3 e inspecionar modelos IFC em 3D. A página inicial traz um pórtico de exemplo com dez barras. O modelo de demonstração é gerado pelo aplicativo.

## Publicar no Streamlit Community Cloud

| Campo | Valor |
| --- | --- |
| Repository | `lucasmec28/robot-ifc` |
| Branch | `main` |
| Main file path | `app.py` |
| Python version (Advanced settings) | **3.12** |

Para executar localmente com Python 3.12, use um ambiente virtual e execute os comandos abaixo.

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

## Barras para o Revit 2024

Carregue um RTD e abra **Revit 2024** para baixar o pacote `.r24` e o complemento. O aplicativo gera os dados das barras diretamente a partir do RTD. O complemento cria os elementos físicos com tipos do projeto ou de uma biblioteca RVT 2024. A variável de ambiente opcional `ROBOT_FAMILY_PREFIX` preenche o filtro inicial das famílias.

Consulte o [guia do complemento](revit2024/LEIA-ME.md) para instalação, critérios de correspondência e limites da leitura RV6. O ZIP é montado pelo app com os arquivos em `revit2024/`. Se a DLL não estiver presente, o instalador compila os fontes no Windows com as referências locais do Revit 2024.

Para testar o aplicativo execute `python -m unittest discover -s tests`. Para conferir o contrato do pacote e as regras de correspondência fora do Revit, compile `tests/ContractTests.cs` com `revit2024/Contract.cs` e referências a System.Core, System.Xml e System.Xml.Linq. Execute o programa sem argumentos para rodar os testes ou passe um arquivo `.r24` e um catálogo de tipos separado por ponto e vírgula. O cabeçalho é `family;type;category;shape;h;b;tw;tf`, com category igual a column ou framing e dimensões em mm com ponto decimal.

## Abrir, inspecionar e medir

- Carregue um arquivo `.rtd` ou `.ifc` de até 300 MB. Com um RTD compatível, clique em **Baixar IFC4** ou **Baixar IFC2x3** para obter a versão desejada. O arquivo IFC2x3 recebe o sufixo `_IFC2x3.ifc`. **Baixar visualizador offline** gera um HTML com a geometria e propriedades do arquivo aberto. Abra esse HTML em um navegador com WebGL.
- Clique em uma peça ou pesquise por número, seção ou nome. O painel mostra os dados disponíveis, incluindo material, nós, comprimento do eixo, ângulo gama e identificador IFC.
- Em **Exibição**, ligue os números das barras, nomes das seções, números dos nós, apoios, liberações e cores por seção. O triângulo azul indica apoio nodal. O círculo magenta identifica uma extremidade com grau de liberdade liberado. O painel mostra os graus de liberdade nos eixos locais da barra.
- Em **Medição**, escolha uma ferramenta e clique nos pontos do modelo. Use a roda para ampliar e confira o realce do encaixe. Os resultados ficam no painel e na vista até desfazer ou limpar. A unidade pode ser alterada entre metros e milímetros.

| Ferramenta | Seleção | Resultado |
| --- | --- | --- |
| Distância | Dois pontos | Distância espacial e componentes globais assinadas ΔX, ΔY e ΔZ, do primeiro ao segundo ponto |
| Ângulo | Três pontos | Ângulo entre os segmentos, com vértice no segundo ponto |
| Ponto ao eixo | Um ponto e uma barra de destino | Menor distância até o segmento do eixo. Se a projeção cair fora da barra, é usada a extremidade mais próxima |

Os encaixes disponíveis são extremidades de eixos, pontos médios, vértices da malha e pontos livres em faces. Para medidas entre eixos de barras, prefira os nós. Para folgas físicas entre perfis, use vértices ou faces. Em faces curvas, a medição segue a malha exibida. O deslocamento e as medidas usam os eixos globais do modelo.

## Unifilar DXF 3D

Para recuperar um DXF exportado anteriormente, deixe o campo RTD/IFC vazio e abra **Corrigir um DXF anterior**. Selecione o DXF e clique em **Baixar DXF corrigido**. O navegador processa o desenho localmente. Também é possível abrir `reparar_dxf.html` diretamente no navegador. O recurso aceita unifilares do Robot IFC de até 32 MB. A alternativa **Baixar DXF R12** conserva os eixos e as camadas, sem os dados estendidos. Use metros como unidade de inserção para o R12.

O exportador substitui vírgulas por pontos e espaços por sublinhados nos nomes das camadas. Por exemplo, o perfil `W250x18,5` usa a camada `EIXO_W250x18.5`. Quando dois nomes resultam na mesma camada, recebem sufixos para manter os perfis separados.

Abra o RTD ou IFC e clique em **Baixar unifilar DXF**. O arquivo contém entidades LINE no espaço de modelo, em metros, com as coordenadas X, Y e Z. As camadas agrupam as barras por seção quando esse dado está disponível. O identificador da barra, a seção e o GlobalId disponível ficam nos dados estendidos (XDATA, aplicativo ROBOT_IFC). Os nós de um RTD são as extremidades das linhas.

- **Robot.** Cada barra exportada liga os nós inicial e final do modelo. As coordenadas vêm diretamente do RTD, inclusive para pilares e diagonais.
- **IFC.** O conversor prioriza eixos explícitos de vigas, pilares, membros e estacas. Também aceita proxies com representação Axis e membros analíticos com eixo ou aresta de referência. Poligonais lineares são exportadas com uma LINE para cada trecho.
- **IFC sem eixo.** Para uma extrusão prismática simples, o conversor liga os centroides das seções de início e fim. Essa linha é geométrica e pode apresentar excentricidade em relação ao eixo de cálculo. A interface informa quantas barras usaram esse recurso e lista as peças omitidas, por exemplo eixos curvos e sólidos recortados ou em malha sem eixo.
- **IFC com representações físicas e analíticas.** Use o download correspondente ao modelo de interesse. As coordenadas estão no sistema do modelo IFC, antes de eventual transformação cartográfica. Interseções, nós próximos e extremidades excêntricas mantêm suas posições de origem.

## Escopo dos formatos

A leitura direta de RTD é experimental. A versão inicial foi conferida em um modelo RV6 de 279 barras retas prismáticas com seções W, L e C. O exportador utiliza os contornos registrados no arquivo, incluindo os raios reconhecidos, a orientação local, o ângulo gama e os números originais de nós e barras. Gera um IfcMember por barra e grava identificadores, rótulos de apoios e liberações no conjunto de propriedades Robot Structural Analysis. Outros objetos RTD recebem contagem de omissão. Geometrias, perfis e organizações internas incompatíveis podem impedir a conversão.

O leitor identifica como cada barra está armazenada e consulta apenas as tabelas usadas pelo modelo. Se faltar o ângulo gama de uma barra, o app adota 0° e informa o número da barra para conferência. Verifique a orientação desses perfis no Robot antes de utilizar o modelo convertido.

Um objeto do tipo barra pode existir no RTD sem elemento associado (`OBA06` igual a zero e seleção `OEATR` vazia). Quando faltar uma referência essencial, o app lista o número e o motivo da omissão, preserva os índices das demais barras e interrompe a leitura se nenhuma barra válida restar. Referências inválidas de material, apoio ou liberação geram avisos e deixam apenas o dado afetado em branco.

O IFC conserva os vazios internos indicados nos contornos RV6. Se o contorno estiver ausente, o leitor só reconstrói seções paramétricas conhecidas quando o tipo, as dimensões, o centro e a área forem compatíveis. Eixos válidos de barras sem perfil confirmado continuam disponíveis no DXF. Confira as listas de omissões antes de usar um IFC marcado como **parcial**. O nome do arquivo também recebe o sufixo `_parcial`.

Quando o contorno textual (SO) está ausente ou vazio, o leitor procura o desenho da seção no próprio RTD (SHRC1, SHDIM e SHRC2). Reconhece desenhos de perfis I de mesas paralelas, cantoneiras simples e duplas e canais de abas inclinadas sem raios. Confere as dimensões, reconstrói os arredondamentos compatíveis e soma a rotação da seção à da barra. No IFC, as duas cantoneiras formam um único membro com perfil composto. Desenhos incompatíveis aparecem na lista de barras sem sólido IFC.

O app avisa quando a área do desenho difere em mais de 1% da área de catálogo registrada no RTD. Essa comparação serve para revisão geométrica. Confira os dados de catálogo antes de calcular quantidades. O complemento do Revit pede revisão para perfis sem correspondência automática.

O IFC de saída é um modelo geométrico de coordenação, em metros. O escopo do exportador cobre eixos retos, seções constantes e posicionamento pelos eixos nodais. Excentricidades, painéis, ligações detalhadas, cargas, combinações e resultados de análise ficam fora desse escopo. Confira o posicionamento quando o modelo usar offsets ou pontos de inserção especiais.

A leitura de IFC usa IfcOpenShell para gerar as malhas dos elementos físicos. Os dados disponíveis dependem do autor do arquivo. Eixos retos explícitos habilitam os encaixes por extremidade e ponto médio. Identificadores de nós e símbolos de apoio e liberação são lidos das propriedades Robot gravadas por este conversor. Elementos com representação que não possam ser tessalados são informados na interface.

Os arquivos carregados são processados no servidor da sessão. O aplicativo não os publica no GitHub. O HTML baixado contém as propriedades e a geometria do modelo, já incorporadas.

## Visualizador

Three.js e OrbitControls r150 são distribuídos em `vendor/`, sob licença MIT. A cópia de OrbitControls usa a distribuição de navegador do Three.js. A renderização do HTML offline funciona sem CDN.
