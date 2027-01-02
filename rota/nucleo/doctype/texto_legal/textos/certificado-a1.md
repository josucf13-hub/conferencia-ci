Leia antes de enviar o seu certificado. Quem envia o certificado aceita este termo em separado dos Termos de uso.

**O certificado A1 é a sua assinatura. Quem tem a chave dele pode assinar em seu nome.** Por isso explicamos o que acontece com ela aqui.

## 1. O que você envia

O arquivo do certificado (.pfx ou .p12) e a senha dele. Dentro do arquivo está a **chave privada**, que é a parte que assina.

## 2. O que o app faz com o arquivo e a senha

1. Abre o arquivo na memória do servidor e confere: se a senha está certa, se é um A1 da ICP-Brasil, se está dentro da validade, se foi revogado, e se o CNPJ e o CPF do responsável são os da sua conta.
2. Separa a chave, cifra e guarda a chave cifrada.
3. Descarta o arquivo e a senha. **Eles não ficam guardados.** Se você precisar do arquivo de novo, use a sua cópia.

**No caminho até o nosso servidor, o arquivo e a senha passam pela Cloudflare**, a empresa que protege a conexão. A conexão é cifrada, mas a Cloudflare consegue tecnicamente ler o que passa por ela.

Ficam guardados também os dados públicos do certificado: titular, CNPJ ou CPF, certificadora, número de série, validade e o nome do arquivo.

## 3. Como a chave fica guardada

- A chave é cifrada com uma chave de dados, e essa chave de dados é cifrada por uma chave mestra que fica num cofre digital da Oracle, em São Paulo. Quem copiasse só o banco de dados não conseguiria usar o seu certificado.
- O app abre a chave só no momento de usar, na memória do servidor, e a esquece em seguida.
- Nenhuma tela mostra nem devolve a chave, nem para você, nem para a nossa equipe.
- **Nenhum sistema é impossível de invadir.** Se desconfiarmos que a sua chave foi exposta, avisamos você e suspendemos a emissão.

## 4. Para que o app usa o seu certificado

**Você autoriza a empresa que cuida do app ({razao_social}, CNPJ {cnpj}) a guardar a sua chave e a usá-la, em seu nome, somente para:**

1. assinar o CT-e, o MDF-e e a NFS-e que você ou alguém autorizado da sua equipe mandar emitir;
2. assinar o cancelamento, a carta de correção, o encerramento, a inclusão de condutor e os outros eventos dessas notas, quando você pedir;
3. identificar você ao enviar e consultar documentos fiscais nos sistemas da SEFAZ, do Emissor Nacional da NFS-e e da ANTT, inclusive para saber as regras da sua cidade na NFS-e antes de você preencher a nota, e para reenviar sozinho uma nota que você já mandou emitir e que ficou sem resposta;
4. buscar na SEFAZ o MDF-e que a transportadora emitiu para a sua viagem, para você ver e acompanhar no app, quando essa função estiver ligada;
5. declarar e encerrar o CIOT do frete pelo app, e consultar o CIOT declarado por ele, quando essa função estiver ligada;
6. consultar na SEFAZ do seu estado, quando ela oferece essa consulta, o cadastro do seu CNPJ. Serve para preencher a inscrição estadual e o endereço que estiverem em branco e para saber se você está liberado para emitir CT-e;
7. perguntar à ANTT se o RNTRC que você informou é do seu CNPJ e está ativo, e se o CIOT que você digitou existe.

**As consultas dos itens 6 e 7 o app faz sozinho.** A da SEFAZ acontece depois que você envia o certificado, quando muda o estado no cadastro e quando você pede o teste do CNPJ. A do RNTRC acontece quando você informa o número. Ao abrir o Conferir, o app pergunta à ANTT pelo RNTRC e pelo CIOT. Nessas consultas o certificado só mostra quem está perguntando. Elas não assinam nota, não declaram nada e não mudam o seu cadastro nesses órgãos.

**Qualquer outro uso está proibido.** Nós não assinamos contrato, procuração, declaração, pedido de crédito nem nenhum outro documento com o seu certificado. Também não entregamos a sua chave guardada a ninguém.

Esta autorização é gratuita, não pode ser passada a outra empresa sem um novo aceite seu e acaba quando você remove o certificado, exclui a conta ou manda parar.

## 5. Quem pode mandar assinar

- Você, pelo aparelho que registrou.
- Na conta da Empresa, as pessoas a quem o Gestor deu permissão de emitir, cada uma pelo próprio aparelho.
- O motorista da frota que recebeu acesso do Gestor, pelo próprio aparelho, **só para encerrar o MDF-e da viagem em que ele dirige**. Ele não vê o certificado e não assina mais nada com ele.

As consultas dos itens 6 e 7 da seção 4 o app faz sem novo pedido, porque você as autoriza ao aceitar este termo.

Quem dirige pela frota e também tem certificado próprio: cada nota usa só o certificado de quem a emite. O da empresa nunca assina a nota do motorista, nem o do motorista assina a nota da empresa.

Cada uso da chave fica registrado com data, hora e motivo.

## 6. O que cabe a você

- Enviar só certificado seu ou da empresa pela qual você responde.
- Guardar o arquivo original e a senha em lugar seguro.
- Não passar o PIN nem o código de acesso para ninguém.
- Se perder o celular, desconfiar de uso indevido ou deixar de responder pela empresa: remova o certificado no app e **peça a revogação à certificadora**. Revogar é cancelar o certificado de vez. Só a empresa onde você comprou consegue fazer isso.

## 7. Como parar

- **Remover:** no app, em Documentos, toque em Remover certificado. A chave é apagada do sistema na hora e não volta. Se houver MDF-e aberto, encerre antes, porque o encerramento também precisa da assinatura.
- **Trocar:** ao enviar um certificado novo, a chave do antigo é apagada.
- **O que fica:** os dados públicos do certificado, como titular, número e validade, ficam até você excluir a conta.
- **Excluir a conta:** a chave é apagada junto. O certificado de uma empresa é dela e continua com ela.
- **Venceu:** o app para de usar a chave na hora. **Foi revogado:** o app confere uma vez por dia e para assim que descobre. Nos dois casos, avisa você. A chave continua guardada, cifrada e sem uso, até você enviar outro certificado, excluir a conta ou pedir a retirada em Eu, Pedir ajuda.

As cópias de segurança do sistema podem conter a chave cifrada por mais um tempo, até serem substituídas. Elas não são usadas para assinar.

## 8. Avisos

O app avisa por e-mail 30, 15 e 7 dias antes de o certificado vencer, quando vencer e se a certificadora revogar.

## 9. O que a lei diz e por que você precisa saber

A norma que criou a ICP-Brasil diz que a chave privada de assinatura é de "exclusivo controle, uso e conhecimento" do titular (Medida Provisória 2.200-2/2001, art. 6º, parágrafo único). O ITI, que cuida da ICP-Brasil, recomenda não dividir a chave nem a senha com ninguém. Por isso esta autorização é escrita, limitada e pode ser retirada a qualquer momento.

**Existe um risco que você precisa conhecer.** A certificadora tem de revogar o certificado de quem descumpre as regras da ICP-Brasil. Não encontramos regra que proíba, com essas palavras, a guarda como fazemos aqui, mas uma certificadora ou o ITI pode entender diferente. Nesse caso, você teria de comprar outro certificado.

Você pode preferir não enviar o certificado a nenhum serviço na internet. Nesse caso, este app não consegue emitir por você, e você pode usar outro programa, com o certificado instalado no seu computador.

## 10. Aceite

Texto da caixa, desmarcada por padrão, ao lado do botão Enviar certificado:

> Li o Termo de guarda e uso do certificado A1. Autorizo o Nota Fácil Caminhoneiro a guardar a chave do meu certificado, cifrada, e a usar essa chave só para os usos listados na seção 4 deste termo.
