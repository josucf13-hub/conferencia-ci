import { capturar, comoAdministrador, entrarNoApp, entrarNoDesk, expect, linkDoEmail, logins, passarPeloCodigo, test } from './apoio';
import { abrirNoFrete, atalho, COLETA, dia, digitar, ENTREGA, entrarComo, estarEm, fotografar, freteDoDia, ROTA, segurar, situacao } from './apoio-frete';

// As telas do Frete fora do caminho feliz (#127), cada uma a partir do cenário que o seed deixa (rota/frete/demonstracao.py).
// O nome do teste diz quem age; o outro lado confere na tela dele.

test('o Caminhoneiro lê o convite da Transportadora e aceita', async ({ page: joao }) => {
  await entrarNoApp(joao, 'tac_cnpj');
  await abrirNoFrete(joao, 'Meus Fretes');
  await joao.getByRole('link', { name: /^Responder ao convite, / }).first().click();
  await expect(joao.getByText(/^Responda até .* Recusar não conta contra você\.$/)).toBeVisible();
  await capturar(joao, 'frete-convite');
  await joao.getByRole('button', { name: /^Aceitar o convite por R\$ / }).click();
  await expect(joao.getByText('Frete contratado', { exact: true })).toBeVisible({ timeout: 15_000 });
});

test('a Transportadora aceita o contrato por período que a Empresa propôs', async ({ page: frota, outraPagina }) => {
  await entrarNoApp(frota, 'gestor_frota');
  await abrirNoFrete(frota, 'Contratos por período');
  const aceitar = frota.getByRole('button', { name: /^Aceitar o contrato, contrato com / });
  await expect(frota.getByText('A Empresa quer reservar um caminhão seu. Leia o que vale no contrato e responda.')).toBeVisible();
  await capturar(frota, 'frete-contrato-proposto');
  await frota.getByRole('article').filter({ has: aceitar }).getByRole('radiogroup', { name: 'Caminhão' }).getByRole('radio', { name: 'DEM4D04' }).click();
  await aceitar.click();
  await expect(aceitar).toHaveCount(0, { timeout: 15_000 });
  const empresa = await outraPagina();
  await entrarNoApp(empresa, 'gestor_sem_frota');
  await abrirNoFrete(empresa, 'Contratos por período');
  await expect(empresa.getByRole('link', { name: /^Publicar uma Carga neste contrato, / })).toHaveCount(2); // o que já valia e este
  await capturar(empresa, 'frete-contratos-empresa');
});

test('a Transportadora manda a Viagem ao Motorista, e ele aceita sem ver o valor', async ({ page: frota, outraPagina }) => {
  await entrarNoApp(frota, 'gestor_frota');
  await abrirNoFrete(frota, 'Atribuir Frete');
  await expect(frota.getByRole('link', { name: `Coleta até ${dia(75)}` })).toBeVisible();
  await capturar(frota, 'frete-atribuir');
  await frota.getByRole('link', { name: `Coleta até ${dia(75)}` }).click();
  await frota.getByRole('radiogroup', { name: 'Motorista' }).getByRole('radio', { name: 'JOAO MOTORISTA DEMONSTRACAO' }).click();
  await frota.getByRole('button', { name: /^Mandar para / }).click();
  await expect(frota.getByText(/ tem até .* para aceitar\.$/)).toBeVisible({ timeout: 15_000 });

  const motorista = await outraPagina();
  await entrarComo(motorista, 'motorista');
  await motorista.goto('/emissor/frete/motorista');
  const nova = motorista.getByRole('article', { name: /^Viagem nova/ }).filter({ hasText: dia(75) });
  await expect(nova).toContainText('Sem resposta até lá, a Viagem volta para');
  await expect(motorista.getByText('R$')).toHaveCount(0);
  await capturar(motorista, 'frete-motorista');
  await nova.getByRole('button', { name: /^Aceitar a Viagem/ }).click();
  await expect(nova).toHaveCount(0, { timeout: 15_000 });
  await frota.reload();
  await expect(frota.getByText(/ tem até .* para aceitar\.$/)).toHaveCount(0);
});

test('o Caminhoneiro registra um Frete fechado fora do app', async ({ page: joao }) => {
  await entrarNoApp(joao, 'tac_cnpj');
  await joao.goto('/emissor/frete/externo');
  await digitar(joao, { 'Nome de quem contratou': 'Armazém Fictício', 'CPF ou CNPJ de quem contratou': '11.222.333/0001-81', Produto: 'Milho em grãos', 'Peso (kg)': '30000', 'Valor do frete (R$)': '2000' });
  for (const [parada, cep, municipio, uf, ponto, quando] of [['coleta', '74000-000', 'Goiânia', 'GO', COLETA, dia(120)], ['entrega', '38440-000', 'Araguari', 'MG', ENTREGA, dia(122)]] as const) {
    await digitar(joao, {
      [`CEP da ${parada}`]: cep, [`Município da ${parada}`]: municipio, [`UF da ${parada}`]: uf, [`Endereço da ${parada}`]: 'Rua Fictícia, 100',
      [`Janela da ${parada}: início (dia/mês/ano hora:minuto)`]: `${quando} 08:00`, [`Janela da ${parada}: fim (dia/mês/ano hora:minuto)`]: `${quando} 18:00`,
      [`Localização da ${parada} copiada do mapa`]: `${ponto.latitude}, ${ponto.longitude}`,
    });
    await joao.getByRole('button', { name: `Usar a localização colada na ${parada}` }).click();
  }
  await capturar(joao, 'frete-externo-registrar');
  await joao.getByRole('button', { name: 'Registrar o Frete externo' }).click();
  await expect(joao.getByText(/^Abaixo do piso da ANTT, que é R\$\s.* O app só avisa\.$/).first()).toBeVisible({ timeout: 15_000 });
  await expect(joao.getByText('Armazém Fictício')).toBeVisible();
  await capturar(joao, 'frete-externo');
});

test('o produtor rural, só com o e-CPF, publica e escolhe quem leva', async ({ page: maria, outraPagina }) => {
  const joao = await outraPagina();
  await entrarNoApp(joao, 'tac_cnpj');
  await abrirNoFrete(joao, 'Mural de Cargas');
  await joao.getByRole('link').filter({ hasText: 'Milho em grãos' }).first().click();
  await joao.getByRole('button', { name: 'Candidatar-me' }).click();
  await expect(joao.getByText('Candidatura enviada. A Empresa vai ver o seu perfil e escolher.')).toBeVisible();
  await entrarComo(maria, 'produtor_rural');
  await abrirNoFrete(maria, 'Minhas Cargas');
  await expect(maria.getByText(/Milho em grãos/).first()).toBeVisible();
  await capturar(maria, 'frete-produtor-rural');
  await maria.getByRole('link', { name: `${ROTA}: Publicada` }).click();
  await maria.getByRole('button', { name: /^Contratar / }).click();
  await expect(maria.getByText('Frete contratado', { exact: true })).toBeVisible({ timeout: 15_000 });
});

test('o caminhão parou na estrada: a Empresa vê o que fazer, e a Viagem segue quando ele volta a andar', async ({ page: motorista, outraPagina }) => {
  const empresa = await outraPagina();
  await entrarNoApp(empresa, 'gestor_sem_frota');
  await abrirNoFrete(empresa, 'Meus Fretes');
  await freteDoDia(empresa, 40).getByRole('link', { name: 'Abrir a Viagem' }).click();
  await situacao(empresa, 'Interrompida');
  await empresa.getByRole('link', { name: /Ocorrência/ }).first().click();
  await expect(empresa.getByRole('article', { name: 'Ocorrência: Pane' })).toContainText('O motor aqueceu na subida.');
  await expect(empresa.getByText('Se o caminhão puder seguir, espere: quem dirige avisa aqui. Se não puder, escolha um destes caminhos.')).toBeVisible();
  await capturar(empresa, 'frete-ocorrencia-empresa');

  await entrarComo(motorista, 'motorista');
  await motorista.goto('/emissor/frete/viagem');
  await situacao(motorista, 'Interrompida');
  await motorista.getByRole('link', { name: /Ocorrência/ }).first().click();
  await expect(motorista.getByRole('button', { name: 'O caminhão seguiu viagem' })).toBeVisible();
  await capturar(motorista, 'frete-ocorrencia-motorista');
  await motorista.getByRole('button', { name: 'O caminhão seguiu viagem' }).click();
  await expect(motorista.getByText(/^O caminhão seguiu em /)).toBeVisible({ timeout: 15_000 });
  await empresa.goto('/emissor/frete/fretes');
  await freteDoDia(empresa, 40).getByRole('link', { name: 'Abrir a Viagem' }).click();
  await situacao(empresa, 'Em trânsito');
});

test('a Empresa cancela antes da coleta, e a culpa que ela põe no outro pode ser contestada', async ({ page: empresa, outraPagina }) => {
  await entrarNoApp(empresa, 'gestor_sem_frota');
  await abrirNoFrete(empresa, 'Meus Fretes');
  await freteDoDia(empresa, 82).getByRole('link', { name: /^Cancelar o Frete/ }).click();
  await expect(empresa.getByText('Para continuar, escolha o motivo.')).toBeVisible();
  await capturar(empresa, 'frete-cancelar');
  await empresa.getByRole('radio', { name: /desistiu/i }).click();
  await empresa.getByRole('button', { name: 'Cancelar o Frete', exact: true }).click();
  await expect(empresa.getByRole('alert').filter({ hasText: 'você não consegue desfazer' })).toBeVisible();
  await empresa.getByRole('button', { name: 'Sim, cancelar' }).click();
  await expect(empresa.getByRole('heading', { name: 'Cancelamento do Frete' })).toBeVisible({ timeout: 15_000 });
  await capturar(empresa, 'frete-cancelado');

  const frota = await outraPagina();
  await entrarNoApp(frota, 'gestor_frota');
  await abrirNoFrete(frota, 'Reputação');
  await frota.getByRole('article', { name: `Cancelamento: ${ROTA}` }).getByRole('button', { name: /^Contestar/ }).click();
  await frota.getByLabel('O que aconteceu').fill('Não desistimos: o caminhão estava pronto.');
  await frota.getByRole('button', { name: 'Enviar contestação' }).click();
  await expect(frota.getByText('Contestação enviada.', { exact: true })).toBeVisible();
  await capturar(frota, 'frete-reputacao-contestada');
});

test('9 horas parado na coleta: a Estadia aparece com a conta, e a Empresa contesta a capacidade antes da saída', async ({ page: joao, outraPagina }) => {
  await entrarNoApp(joao, 'tac_cnpj');
  await abrirNoFrete(joao, 'Meus Fretes');
  await freteDoDia(joao, 61).getByRole('link', { name: 'Abrir a Viagem' }).click();
  await expect(joao.getByRole('group', { name: 'Estadia na coleta' })).toContainText(/Estadia contando\. Na última atualização: R\$\s/);
  await capturar(joao, 'frete-estadia-contando');

  const empresa = await outraPagina();
  await entrarNoApp(empresa, 'gestor_sem_frota');
  await abrirNoFrete(empresa, 'Meus Fretes');
  await freteDoDia(empresa, 61).getByRole('link', { name: 'Abrir a Viagem' }).click();
  // A entrega tem a dela, com o mesmo botão.
  await empresa.getByRole('group', { name: 'Capacidade do caminhão na coleta' }).getByRole('button', { name: 'Contestar a capacidade' }).click();
  await empresa.getByLabel('Por que a capacidade não está certa?').fill('O caminhão que chegou é de 14 toneladas.');
  await empresa.getByRole('button', { name: 'Enviar a contestação da capacidade' }).click();
  await expect(empresa.getByText(/A Empresa contestou a capacidade|contestou/).first()).toBeVisible({ timeout: 15_000 });

  await estarEm(joao, COLETA);
  await joao.reload();
  await segurar(joao, 'Liberado');
  await fotografar(joao);
  await joao.getByRole('button', { name: 'Próxima placa' }).click({ timeout: 15_000 }); // a da vez já é a entrega
  await expect(joao.getByRole('group', { name: 'Estadia na coleta' })).toContainText(/Estadia: R\$\s.*Contestada\./, { timeout: 15_000 });
  await expect(joao.getByRole('button', { name: 'Fotografar o documento' })).toBeVisible();
  await capturar(joao, 'frete-estadia-contestada');
});

test('o Caminhoneiro marca "Não recebi" e depois que recebeu com atraso, e avalia a Empresa', async ({ page: joao }) => {
  await entrarNoApp(joao, 'tac_cnpj');
  await abrirNoFrete(joao, 'Pagamentos');
  await expect(joao.getByRole('button', { name: `Não recebi o pagamento final, ${ROTA}` }).first()).toBeVisible();
  await capturar(joao, 'frete-pagamentos');
  await joao.getByRole('button', { name: `Não recebi o pagamento final, ${ROTA}` }).first().click();
  await joao.getByRole('button', { name: 'Confirmar que não recebi' }).click();
  await expect(joao.getByText(/Não recebido/).first()).toBeVisible({ timeout: 15_000 });
  await capturar(joao, 'frete-nao-recebi');
  await joao.getByRole('button', { name: `Recebi o pagamento final, ${ROTA}` }).first().click();
  await joao.getByRole('button', { name: 'Recebi agora, com atraso' }).click();
  await abrirNoFrete(joao, 'Reputação');
  const avaliar = joao.getByRole('article', { name: /^Avaliar / }).first();
  await expect(avaliar.getByRole('radiogroup')).toHaveCount(3);
  for (const grupo of await avaliar.getByRole('radiogroup').all()) await grupo.getByRole('radio').nth(3).click();
  await capturar(joao, 'frete-avaliar');
  await avaliar.getByRole('button', { name: /^Enviar avaliação/ }).click();
  await expect(joao.getByText('Avaliação enviada.')).toBeVisible();
});

test('a Entidade aprova o pedido da Maria e vê só totais', async ({ page }) => {
  await entrarComo(page, 'admin_entidade');
  await page.goto('/emissor/entidade');
  if (await page.getByRole('button', { name: 'Aceitar o termo da rede' }).isVisible({ timeout: 5_000 }).catch(() => false)) {
    await capturar(page, 'entidade-termo');
    await page.getByRole('button', { name: 'Aceitar o termo da rede' }).click();
  }
  await expect(page.getByText('Você vê cadastros e totais. Os Fretes são de quem fechou.')).toBeVisible();
  const aprovar = page.getByRole('button', { name: 'Aprovar MARIA DO PAA DEMONSTRACAO' }); // outras pessoas do seed também esperam
  await aprovar.click();
  await expect(aprovar).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByText(/CARGA-|FRETE-/)).toHaveCount(0);
  await capturar(page, 'entidade');
});

test('quem recebe a carga abre o link do e-mail e vê a entrega sem valor nem telefone', async ({ page }) => {
  const link = await linkDoEmail('recebimento-demonstracao@example.com', '/frete/entrega');
  await page.goto(link);
  await expect(page.getByText('Entre para ver a entrega')).toBeVisible();
  await expect(page.getByText(/R\$/)).toHaveCount(0);
  await capturar(page, 'frete-recebedor-link');

  // Com conta, ela diz o nome e passa a receber por aquela Empresa. Nem assim vê valor.
  await page.getByRole('link', { name: 'Entrar', exact: true }).click();
  const nova = { cpf: '39053344705', email: 'recebimento-demonstracao@example.com' };
  await passarPeloCodigo(page, nova, nova);
  await page.getByLabel('Seu nome').fill('Rita da Doca');
  await page.getByRole('button', { name: 'Continuar' }).click();
  await expect(page.getByRole('article', { name: /^NF-e / }).first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/R\$/)).toHaveCount(0);
  await capturar(page, 'frete-recebedor');
});

test('a equipe abre as filas do Frete no Desk e decide a denúncia vencida', async ({ page }) => {
  const api = await comoAdministrador();
  const { data } = await (await api.get('/api/resource/Denuncia', { params: { order_by: 'creation desc', limit_page_length: '1' } })).json();
  await api.dispose();
  await entrarNoDesk(page, logins().operadora);
  await page.goto('/desk/denuncia');
  const naLista = page.locator(`a[href*="${data[0].name}"]`).first(); // a lista mostra o motivo, não o código
  await expect(naLista).toBeVisible();
  await capturar(page, 'desk-frete-denuncias');
  // Pelo toque, como a equipe abre. Trocar de endereço cancela a contagem que a lista do Frappe repete sozinha, e o WebKit
  // acusa "undefined" no console: o render_count dele não trata o pedido cancelado.
  await naLista.click();
  const ficha = page.locator('#page-Denuncia'); // a lista continua na página, escondida, com um filtro "situacao" igual
  await expect(ficha.getByText('Relato fictício da demonstração: o anúncio não confere.').first()).toBeVisible();
  await capturar(page, 'desk-frete-denuncia');

  await ficha.locator('[data-fieldname="situacao"] select').selectOption('Improcedente');
  await ficha.locator('[data-fieldname="resposta"] textarea').fill('O anúncio confere com a nota da Empresa.');
  await page.keyboard.press('Tab'); // ao sair do campo o Desk redesenha o Salvar: o clique dado junto se perde
  await page.locator('.primary-action:visible').first().click();
  const depois = await comoAdministrador();
  await expect.poll(async () => {
    const { data: lida } = await (await depois.get(`/api/resource/Denuncia/${data[0].name}`)).json();
    return [lida.situacao, !!lida.decidido_em];
  }, { timeout: 15_000 }).toEqual(['Improcedente', true]);
  await depois.dispose();
});
