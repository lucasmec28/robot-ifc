# Robot IFC para Revit 2024

O aplicativo lê o RTD diretamente e gera um arquivo de barras com extensão `.r24`. O comando do Revit 2024 transforma esses dados em instâncias de famílias estruturais. O projeto fica aberto para conferência e salvamento. O computador que executa o Revit dispensa a instalação do Robot e do vínculo oficial entre os programas.

## Instalar no Windows

1. Feche o Revit, extraia todo o ZIP em uma pasta local e confira a procedência dos arquivos. Este complemento é experimental e a DLL não tem assinatura digital.
2. Execute **Instalar.cmd**. O instalador usa as bibliotecas do Revit 2024 da máquina. Se o pacote vier sem a DLL, ele a compila localmente com o .NET Framework 4.8. A instalação vale só para o usuário atual e fica em `%APPDATA%\Autodesk\Revit\Addins\2024`.
3. Abra o Revit 2024. O Revit pode pedir confirmação do carregamento. Siga as regras de TI da empresa. O comando fica em **Complementos → Ferramentas externas → Robot - Importar barras**.

Se a pasta do Revit não for detectada, execute `.\Instalar.ps1 -RevitDir "D:\Autodesk\Revit 2024"` no Windows PowerShell, ajustando o caminho. Para recompilar, acrescente `-Compilar`. Para remover o complemento, feche o Revit e execute **Desinstalar.cmd**.

## Criar só as barras

1. No app, abra o RTD. Na seção **Revit 2024**, informe o início do nome das famílias da empresa, confira as medidas e baixe o arquivo **.r24**. Deixar o prefixo vazio permite pesquisar todas as famílias.
2. Crie um projeto estrutural vazio no Revit 2024. Abra **Robot - Importar barras** e selecione o arquivo. Se já houver tipos carregados, use o próprio projeto. Para consultar um projeto de referência, escolha **Escolher outro RVT 2024 como biblioteca**. Se a biblioteca for compartilhada, use uma cópia desanexada. O comando copia tipos e dependências, sem inserir as peças e ligações do projeto de referência. Em caso de conflito, os tipos existentes no destino são preservados e as dimensões são verificadas.
3. Confira a família, o tipo, a função e as dimensões por grupo. Escolha um tipo para cada pendência ou marque a opção de importação parcial. Um perfil vertical disponível apenas como quadro estrutural requer confirmação e usa a categoria de quadro estrutural no Revit. A opção de importação parcial também permite testar um grupo por vez.
4. Confira a vista 3D, os eixos, a orientação, os níveis e os materiais. Salve em **Arquivo → Salvar como → Projeto** e escolha um nome novo. Não sobrescreva a biblioteca.

## Critérios e limites do piloto

- Versões-alvo do Robot 2024, 2026 e 2027 com estrutura interna RV6 compatível. A leitura direta do RTD é experimental. Um arquivo real do Robot 2027 foi usado no teste de extração e correspondência. As demais versões ainda exigem verificação com amostras reais. Não há conversão de arquivos RVT para versões anteriores.
- A geometria identifica perfis I/W, U/C e cantoneiras L a partir do contorno. Comparam-se altura, largura, espessura de alma e espessura de mesa em mm. Tolerâncias de triagem de 0,50 mm nas dimensões externas e 0,15 mm nas espessuras. Em cantoneiras, o app sinaliza divergências de espessura superiores a 0,30 mm para nomes métricos reconhecidos com três medidas. Uma sugestão geométrica requer revisão de material, raios, inclinação das mesas e norma aplicável.
- A correspondência automática requer um único candidato compatível. Pilares têm preferência por tipos de pilar. Tipos diferentes, sem dimensões suficientes ou com geometria desconhecida exigem escolha manual. Confira se a escolha é aceitável. O plugin não dimensiona nem aprova substituições.
- Barras verticais são tratadas como pilares. Inclinadas e grupos de contraventamento reconhecidos são tratados como diagonais. As demais são vigas. Essa classificação pode exigir revisão em estruturas inclinadas.
- O arquivo guarda os eixos em mm, o ângulo gama em radianos e os números dos nós e barras. A origem é a origem interna do Revit. O comando usa os níveis disponíveis e pode criar níveis de referência se faltarem. A marca começa por R-. O material é atribuído quando existe um material homônimo gravável. Caso contrário, o nome do Robot fica nos comentários.
- A importação cobre barras retas e prismáticas. Não abrange ligações, chapas, painéis, excentricidades, cargas, apoios, liberações nem resultados. Os eixos físicos podem diferir da geometria esperada quando as famílias têm origem própria. Confira principalmente perfis L e U e a rotação de peças verticais.
- Reimportar o mesmo RTD ignora números de barras já gravados por esta ferramenta no projeto e permite completar uma importação parcial. Modificar o arquivo de origem muda a identificação. Use um projeto novo para outra revisão, pois não há sincronização ou remoção automática.
- A seleção entra em uma transação. Um erro de criação ou desvio de eixo superior a 1 mm interrompe o lote. Confira as mensagens do Revit. Para isolar um problema, escolha poucos grupos e use importação parcial. As sugestões foram testadas fora do Revit. A criação de instâncias e o salvamento do RVT exigem validação no Revit 2024 para Windows.
