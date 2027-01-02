import { fireEvent, renderRouter, screen } from 'expo-router/testing-library';

// Frete dentro da cidade (#66). As regras são do servidor (rota/emissor/test_nfse.py).
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}) }));

const nota = (mudancas: Record<string, unknown> = {}) => ({
  name: 'NOTA-1', situacao: 'Rascunho', pendencias: [], documentos: [], participantes: [], nfes: [], ...mudancas,
});
const AVISO = { texto: 'O CIOT é obrigatório também no frete dentro da cidade, e quem gera é quem contratou o frete.', mensagem: 'Olá! Preciso do CIOT.' };

const corpos: Record<string, unknown> = {};
const urls: string[] = [];
function servidor(respostas: Record<string, unknown>) {
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    urls.push(url);
    const metodo = url.split('?')[0].split('.').pop() as string;
    corpos[metodo] = init?.body ? JSON.parse(init.body) : undefined;
    return { json: async () => ({ message: respostas[metodo] }) };
  }) as unknown as typeof fetch;
}

it('origem e destino na mesma cidade: confere o Emissor Nacional antes de preencher o resto', async () => {
  servidor({ conferir_cidade: { pedido: 'P1' }, resposta: { resultado: { aviso: 'Goiânia não emite a NFS-e pelo Emissor Nacional.' } } });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE
  await fireEvent.changeText(screen.getByLabelText('Cidade de origem'), 'Goiânia');
  await fireEvent.changeText(screen.getByLabelText('Cidade de destino'), 'Goiâni');
  expect(urls.some((u) => u.includes('conferir_cidade'))).toBe(false); // o destino ainda não é uma cidade
  await fireEvent.changeText(screen.getByLabelText('Cidade de destino'), 'Goiânia'); // o estado vem junto

  expect(await screen.findByText('Goiânia não emite a NFS-e pelo Emissor Nacional.')).toBeTruthy();
  expect(urls.pop()).toContain('fila.resposta?pedido=P1'); // a consulta abre o A1 só no worker (ADR 0007)
  expect(urls.pop()).toContain('conferir_cidade?municipio=Goi%C3%A2nia&uf=GO');
});

it('Emissor Nacional sem resposta: a tela diz quem está fora do ar e que o app tenta de novo', async () => {
  servidor({ ler: nota({ situacao: 'Emitindo', motivo_situacao: 'O autorizador da NFS-e não respondeu.', motivo_codigo: 'Sem resposta', documentos: [{ tipo: 'NFS-e', situacao: 'Reservado' }] }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('O Emissor Nacional está fora do ar')).toBeTruthy();
  expect(screen.getByText('O Emissor Nacional não respondeu')).toBeTruthy();
  expect(screen.queryByText(/SEFAZ/)).toBeNull();
});

it('NFS-e autorizada sem CIOT: mostra o aviso com a mensagem pronta e guarda o número depois', async () => {
  servidor({ ler: nota({ situacao: 'Autorizada', ciot_aviso: AVISO, documentos: [{ tipo: 'NFS-e', situacao: 'Autorizado' }] }), salvar: nota() });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(AVISO.texto)).toBeTruthy();
  expect(screen.getByText(AVISO.mensagem)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('CIOT'), '123456789012');
  await fireEvent.changeText(screen.getByLabelText('CPF ou CNPJ de quem gerou o CIOT'), '33444555000181');
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar o CIOT' }));
  expect(corpos.salvar).toEqual({ nota: 'NOTA-1', ciot: '123456789012', ciot_documento: '33444555000181' });
});

it('Autônomo na cidade: o passo a passo da procuração à CNTA aparece com as imagens e volta com o E0718', async () => {
  const passo = { cnpj: '11444777000161', de_novo: true, pela_cnta: true };
  servidor({ ler: nota({ situacao: 'Rejeitada', motivo_situacao: 'E0718: A NFS-e sai com a CNTA como sua procuradora.', passo_a_passo_procuracao: passo }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(/A procuração à CNTA não está valendo/)).toBeTruthy();
  expect(screen.getAllByRole('img')).toHaveLength(5); // uma imagem por passo
  expect(screen.getByText(/informe o CNPJ da CNTA como procuradora: 11.444.777\/0001-61/)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Abrir o Portal de Serviços da Receita Federal' })).toBeTruthy();
});

const NFSE = { tipo: 'NFS-e', chave: '1'.repeat(42), autorizado_em: '2026-12-20 10:00:00' };
const ACOES = { Cancelar: { pode: true, motivo: null, ate: null, antes: null, so_o_ciot: false } }; // rota.emissor.acoes.da_nota

it('cancelar a NFS-e pede o porquê e o motivo, sem perguntar da viagem, e mostra o resultado', async () => {
  const cancelada = nota({
    situacao: 'Cancelada', documentos: [{ ...NFSE, situacao: 'Cancelado' }],
    eventos: [{ name: 'E1', chave: NFSE.chave, tipo_evento: '101101', descricao: 'Cancelamento', registrado_em: '2026-12-21 09:00:00' }],
  });
  servidor({ ler: nota({ situacao: 'Autorizada', acoes: ACOES, documentos: [{ ...NFSE, situacao: 'Autorizado' }] }), cancelar: cancelada });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('O prazo é o da prefeitura que emitiu a nota.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Cancelar' }));
  expect(screen.queryByText('A viagem já começou?')).toBeNull();
  expect(screen.getByText('Depois de cancelada, a NFS-e não volta a valer.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'O frete não aconteceu' }));
  expect(screen.queryByLabelText('Motivo do cancelamento (15 letras ou mais)')).toBeNull(); // só Outro motivo pede para escrever
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar o cancelamento' }));

  expect(await screen.findByText('A NFS-e não vale mais. Se o frete for acontecer, emita outra.')).toBeTruthy();
  expect(corpos.cancelar).toEqual({ nota: 'NOTA-1', viagem_iniciada: '0', codigo: '2', justificativa: 'O frete não aconteceu' });
  expect(screen.getByText('NFS-e cancelada')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull();
});

it('a prefeitura não deixou cancelar: o que fazer agora fica aberto na tela e a NFS-e segue autorizada', async () => {
  const motivo = 'E0822: Passou o prazo que a prefeitura dá para cancelar. A NFS-e continua valendo.';
  servidor({ ler: nota({ situacao: 'Autorizada', acoes: ACOES, motivo_situacao: motivo, documentos: [{ ...NFSE, situacao: 'Autorizado' }] }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(`Pedido de cancelamento: ${motivo}`)).toBeTruthy();
  expect(screen.queryByText(/SEFAZ/)).toBeNull();
  expect(screen.getByRole('button', { name: 'Cancelar' })).toBeTruthy();
});

const arquivos = (situacao: string) => ({ name: 'NOTA-1', trava_legal: 0, guardar_ate: null, eventos: [], documentos: [{ ...NFSE, situacao }] });

it('a NFS-e autorizada mostra o QR da consulta pública e manda o DANFSe', async () => {
  const documento = { ...NFSE, qrcode: 'https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave=1' };
  servidor({ ler: nota({ situacao: 'Autorizada', documentos: [{ ...documento, situacao: 'Autorizado' }] }), da_nota: arquivos('Autorizado') });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('QR da NFS-e, do frete')).toBeTruthy();
  expect(screen.queryByText('Ver os 44 números')).toBeNull();
  expect(await screen.findByRole('button', { name: 'Mandar o PDF da nota de serviço' })).toBeTruthy();
});

it('a NFS-e cancelada sai marcada e sem QR', async () => {
  servidor({ ler: nota({ situacao: 'Cancelada', documentos: [{ ...NFSE, situacao: 'Cancelado' }] }), da_nota: arquivos('Cancelado') });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByRole('button', { name: 'Mandar o PDF da nota de serviço cancelada' })).toBeTruthy();
  expect(screen.queryByText('QR da NFS-e, do frete')).toBeNull();
});

it('sem o passo a passo do servidor, a tela não mostra a procuração', async () => {
  servidor({ ler: nota({ situacao: 'Autorizada', documentos: [{ tipo: 'NFS-e', situacao: 'Autorizado' }] }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect((await screen.findAllByText(/autorizad/i)).length).toBeGreaterThan(0);
  expect(screen.queryByText(/procuração/)).toBeNull();
});

it('a Nota só da Estadia não pede dado nenhum: confere e emite (#106)', async () => {
  const chave = '5'.repeat(44);
  const daEstadia = nota({ situacao: 'Pronta para emitir', so_estadia: 1, valor_estadia: 150, cte_complementado: chave });
  servidor({ ler: daEstadia, emitir: { ...daEstadia, situacao: 'Autorizada', documentos: [{ tipo: 'CT-e', situacao: 'Autorizado' }] } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText(/CT-e complementar, ligado ao CT-e do frete/)).toBeTruthy();
  expect(screen.getByText(new RegExp(Array(11).fill('5555').join(' ')))).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Conferir' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir' }));
  expect(corpos.emitir).toEqual({ nota: 'NOTA-1' });
  expect(await screen.findByText('CT-e complementar autorizado. A Estadia já está em documento.')).toBeTruthy();
});

it('a Nota do complemento do frete diz que é o frete, e não a Estadia (A1)', async () => {
  const doFrete = nota({ situacao: 'Pronta para emitir', so_estadia: 1, valor_estadia: 0, valor_frete: 780, cte_complementado: '5'.repeat(44) });
  servidor({ ler: doFrete, emitir: { ...doFrete, situacao: 'Autorizada', documentos: [{ tipo: 'CT-e', situacao: 'Autorizado' }] } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('Conferir o complemento do frete')).toBeTruthy();
  expect(screen.getByText(/780/)).toBeTruthy();
  expect(screen.queryByText(/Estadia/)).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir' }));
  expect(await screen.findByText('CT-e complementar autorizado. O complemento do frete já está em documento.')).toBeTruthy();
});
