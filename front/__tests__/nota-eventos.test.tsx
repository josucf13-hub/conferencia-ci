import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// Depois de emitir (#60): Descarreguei, Cancelar, Incluir condutor e Carta de correção, assinados pelo aparelho.
jest.mock('expo-document-picker', () => ({ getDocumentAsync: async () => ({ canceled: false, assets: [{ base64: 'data:image/jpeg;base64,Rk9UTw==' }] }) }));
jest.mock('../src/aparelho', () => ({
  assinatura: async (acao: string, referencia: string) => ({ 'X-Rota-Aparelho': `desafio.${acao}-${referencia}` }),
}));

// Formato de rota.emissor.emissao.ler e rota.emissor.eventos (rota/emissor/test_eventos.py).
const cte = { tipo: 'CT-e', situacao: 'Autorizado', cstat: '100', chave: '5226'.padEnd(44, '1') };
const mdfe = { tipo: 'MDF-e', situacao: 'Autorizado', cstat: '100', chave: '5226'.padEnd(44, '2') };
const sim = { pode: true, motivo: null, ate: null, antes: null, so_o_ciot: false };
const MOTIVO = 'Não cancela mais: a viagem já aconteceu, porque o MDF-e desta Nota foi encerrado.';
const encerrada_ = { Cancelar: { ...sim, pode: false, motivo: MOTIVO }, 'Carta de correção': sim }; // o que o servidor devolve depois do Descarreguei
const autorizada = {
  acoes: { Cancelar: sim, Encerrar: sim, 'Incluir condutor': sim, 'Carta de correção': sim },
  name: 'NOTA-1', situacao: 'Autorizada', motivo_situacao: null, origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia',
  participantes: [], nfes: [], pendencias: [] as string[], documentos: [cte, mdfe], eventos: [], marca: null,
};

type Chamada = { url: string; corpo?: Record<string, unknown>; cabecalhos?: Record<string, string> };
const chamadas: Chamada[] = [];
function servidor(respostas: Record<string, unknown[]>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string; headers?: Record<string, string> }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined, cabecalhos: init?.headers });
    const fila = respostas[url.split('?')[0].split('.').pop() as string] ?? [[]];
    return { json: async () => ({ message: fila.length > 1 ? fila.shift() : fila[0] }) };
  }) as unknown as typeof fetch;
}
const chamada = (metodo: string) => chamadas.find((c) => c.url.endsWith(`eventos.${metodo}`))!;

it('Descarreguei encerra o MDF-e com a assinatura do aparelho', async () => {
  servidor({ ler: [autorizada], encerrar: [{ ...autorizada, situacao: 'Encerrada', acoes: encerrada_, documentos: [cte, { ...mdfe, situacao: 'Encerrado' }] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Descarreguei' }));

  expect(chamada('encerrar').corpo).toEqual({ nota: 'NOTA-1' });
  expect(chamada('encerrar').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Encerrar-NOTA-1' });
  expect(await screen.findByText('Viagem encerrada')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Descarreguei' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Incluir condutor' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Carta de correção' })).toBeTruthy(); // o CT-e segue autorizado
});

it('enquanto a SEFAZ responde, a tela diz Encerrando, e cada mudança de situação sobe a tela até o título', async () => {
  const subiu = jest.fn();
  Object.defineProperty(Object.prototype, 'scrollIntoView', { value: subiu, configurable: true }); // no Jest a View não é um elemento da página
  try {
    servidor({ ler: [autorizada], encerrar: [{ ...autorizada, situacao: 'Emitindo', evento_pedido: 'Encerrar', acoes: {} }] });
    await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
    const botao = await screen.findByRole('button', { name: 'Descarreguei' });
    subiu.mockClear();
    await fireEvent.press(botao);
    expect(await screen.findByText('Encerrando a viagem')).toBeTruthy();
    expect(screen.queryByText('Enviando para a SEFAZ')).toBeNull();
    expect(subiu).toHaveBeenCalledTimes(1);
  } finally {
    Reflect.deleteProperty(Object.prototype, 'scrollIntoView');
  }
});

it('cancelar pergunta se a viagem começou, pede o motivo e envia assinado', async () => {
  servidor({ ler: [autorizada], cancelar: [{ ...autorizada, situacao: 'Emitindo', acoes: {} }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Cancelar' }));
  expect(screen.getByText('A viagem já começou?')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Confirmar o cancelamento' })).toBeNull(); // só depois da resposta
  await fireEvent.press(screen.getByRole('button', { name: 'Não, o caminhão não saiu' }));
  expect(screen.getByRole('button', { name: 'Confirmar o cancelamento' })).toBeDisabled(); // sem motivo não vai
  expect(screen.queryByLabelText('Motivo do cancelamento (15 letras ou mais)')).toBeNull();
  await fireEvent.press(screen.getByRole('radio', { name: 'O frete não aconteceu' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar o cancelamento' }));

  expect(chamada('cancelar').corpo).toEqual({ nota: 'NOTA-1', justificativa: 'O frete não aconteceu', viagem_iniciada: '0' });
  expect(chamada('cancelar').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Cancelar-NOTA-1' });
  expect(await screen.findByText(/Enviando para a SEFAZ/)).toBeTruthy();
});

it('sem documento autorizado, Cancelar ainda cancela o CIOT gerado (#89)', async () => {
  const rejeitada = { ...autorizada, situacao: 'Rejeitada', acoes: { Cancelar: { ...sim, so_o_ciot: true } }, documentos: [{ ...cte, situacao: 'Rejeitado', cstat: '746' }] };
  servidor({ ler: [rejeitada], cancelar: [{ ...rejeitada, situacao: 'Emitindo', acoes: {} }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Cancelar' }));
  expect(screen.queryByText('A viagem já começou?')).toBeNull(); // sem CT-e nem MDF-e o caminhão não saiu
  await fireEvent.press(screen.getByRole('radio', { name: 'Outro motivo' }));
  await fireEvent.changeText(screen.getByLabelText('Motivo do cancelamento (15 letras ou mais)'), 'Frete desfeito pelo contratante');
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar o cancelamento' }));

  expect(chamada('cancelar').corpo).toEqual({ nota: 'NOTA-1', justificativa: 'Frete desfeito pelo contratante', viagem_iniciada: '0' });
});

it('Nota da frota autorizada: os PDFs vão ao motorista por e-mail ou WhatsApp (#87)', async () => {
  servidor({ ler: [{ ...autorizada, motorista: 'mo1' }], enviar_ao_motorista: [{ enviado: true }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Enviar ao motorista por WhatsApp' }));
  expect(chamadas.find((c) => c.url.endsWith('emissao.enviar_ao_motorista'))!.corpo).toEqual({ nota: 'NOTA-1', canal: 'WhatsApp' });
  expect(await screen.findByText('Os documentos foram para o motorista por WhatsApp.')).toBeTruthy();
});

it('o aviso da ANTT ao transportador aparece na Nota (#89)', async () => {
  servidor({ ler: [{ ...autorizada, antt_aviso: 'Aviso de teste da ANTT ao transportador.' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('Aviso de teste da ANTT ao transportador.')).toBeTruthy();
});

it('viagem iniciada não cancela, encerra no município onde o caminhão parou', async () => {
  servidor({ ler: [autorizada], encerrar: [{ ...autorizada, situacao: 'Encerrada', acoes: encerrada_, documentos: [cte, { ...mdfe, situacao: 'Encerrado' }] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Cancelar' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, a viagem começou' }));

  expect(screen.getByText(/Ajuste SINIEF 09\/07.*Ajuste SINIEF 21\/10/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Confirmar o cancelamento' })).toBeNull();
  expect(screen.queryByLabelText('Motivo do cancelamento (15 letras ou mais)')).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Cidade onde o caminhão parou'), 'Uberaba');
  await fireEvent.press(screen.getByRole('button', { name: 'Encerrar o MDF-e aqui' }));

  expect(chamada('encerrar').corpo).toEqual({ nota: 'NOTA-1', local: { uf: 'MG', municipio: 'Uberaba' } });
  expect(chamada('encerrar').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Encerrar-NOTA-1' });
  expect(chamadas.some((c) => c.url.endsWith('eventos.cancelar'))).toBe(false);
  expect(await screen.findByText('Viagem encerrada')).toBeTruthy();
});

it('passadas as 24 horas do MDF-e sem sair, encerra na coleta para depois cancelar o CT-e', async () => {
  const Cancelar = { ...sim, pode: false, motivo: 'Passou o prazo', ate: '2026-12-31 14:03:11.000000', antes: { municipio: 'Goiânia', uf: 'GO' } };
  const nota = { ...autorizada, origem_uf: 'GO', acoes: { ...autorizada.acoes, Cancelar } };
  servidor({ ler: [nota], encerrar: [{ ...nota, situacao: 'Emitindo', acoes: {} }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Cancelar' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Não, o caminhão não saiu' }));
  expect(screen.queryByLabelText('Motivo do cancelamento (15 letras ou mais)')).toBeNull();
  expect(screen.getByText(/cancele o CT-e, até 31\/12\/2026, 14h03/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Encerrar o MDF-e em Goiânia' }));

  expect(chamada('encerrar').corpo).toEqual({ nota: 'NOTA-1', local: { uf: 'GO', municipio: 'Goiânia' } });
});

it('passados os 7 dias do CT-e, a tela não promete cancelar e ainda deixa encerrar onde o caminhão parou', async () => {
  const motivo = 'Passou o prazo para cancelar: o CT-e só cancela até 168 horas (7 dias) depois de autorizado. O MDF-e continua aberto: encerre onde o caminhão está.';
  const nota = { ...autorizada, acoes: { ...autorizada.acoes, Cancelar: { ...sim, pode: false, motivo } } };
  servidor({ ler: [nota], encerrar: [{ ...nota, situacao: 'Emitindo', acoes: {} }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(motivo)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull();
  expect(screen.queryByText(/volte aqui e cancele o CT-e/)).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Encerrar em outra cidade' }));
  await fireEvent.changeText(screen.getByLabelText('Cidade onde o caminhão parou'), 'Uberaba');
  await fireEvent.press(screen.getByRole('button', { name: 'Encerrar o MDF-e aqui' }));

  expect(chamada('encerrar').corpo).toEqual({ nota: 'NOTA-1', local: { uf: 'MG', municipio: 'Uberaba' } });
});

it('descarregar em um estado mantém o outro MDF-e e o CIOT abertos', async () => {
  const mg = { ...mdfe, grupo: 'MG' };
  const sp = { ...mdfe, grupo: 'SP', chave: '5226'.padEnd(44, '3') };
  const duas = { ...autorizada, destino_municipio: 'Campinas', ciot: '123456789012', ciot_gerado: 1, ciot_situacao: 'Declarado', documentos: [cte, mg, sp] };
  servidor({ ler: [duas], encerrar: [{ ...duas, documentos: [cte, { ...mg, situacao: 'Encerrado' }, sp] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Descarreguei' }));
  expect(chamadas.some((c) => c.url.endsWith('eventos.encerrar'))).toBe(false); // pede a escolha antes
  await fireEvent.press(screen.getByRole('button', { name: 'Descarreguei em MG' }));

  expect(chamada('encerrar').corpo).toEqual({ nota: 'NOTA-1', chave: mg.chave });
  expect(chamada('encerrar').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Encerrar-NOTA-1' });
  expect(await screen.findByText(/MDF-e de MG/)).toBeTruthy(); // a situação de cada MDF-e, com a UF
  expect(screen.getByRole('button', { name: 'Descarreguei' })).toBeTruthy(); // o de SP segue aberto
  expect(screen.getByRole('button', { name: 'Incluir condutor' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Encerrar o CIOT' })).toBeNull();
});

it('carta de correção mostra o que a lei não deixa corrigir', async () => {
  servidor({ ler: [autorizada], corrigir: [autorizada] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Carta de correção' }));
  expect(screen.getByText(/art. 58-B/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'Outra informação' }));
  await fireEvent.changeText(screen.getByLabelText('Grupo do CT-e (por exemplo, compl)'), 'ide');
  await fireEvent.press(screen.getByRole('radio', { name: 'Observação' })); // da lista, ninguém escreve o nome do campo
  expect(screen.queryByLabelText('Grupo do CT-e (por exemplo, compl)')).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Como é o certo'), 'Entrega no galpão 2');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar a carta de correção' }));

  expect(chamada('corrigir').corpo).toEqual({ nota: 'NOTA-1', grupo: 'compl', campo: 'xObs', valor: 'Entrega no galpão 2' });
  expect(chamada('corrigir').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Carta de correção-NOTA-1' });
});

it('incluir condutor manda o nome e o CPF, assinados pelo aparelho', async () => {
  const entrou = { tipo_evento: '110114', descricao: 'Incluir condutor', registrado_em: '2026-12-22 14:30:00', condutor: 'MARIA DO VOLANTE' };
  servidor({ ler: [autorizada], incluir_condutor: [{ ...autorizada, eventos: [entrou, entrou] }] }); // um por MDF-e
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Incluir condutor' }));
  await fireEvent.changeText(screen.getByLabelText('Nome do condutor'), 'Maria do Volante');
  await fireEvent.changeText(screen.getByLabelText('CPF do condutor'), '98765432100');
  await fireEvent.press(screen.getByRole('button', { name: 'Incluir o condutor' }));
  expect(chamada('incluir_condutor').corpo).toMatchObject({ nota: 'NOTA-1', nome: 'Maria do Volante' });
  expect(String(chamada('incluir_condutor').corpo?.cpf).replace(/\D/g, '')).toBe('98765432100');
  expect(chamada('incluir_condutor').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Incluir condutor-NOTA-1' });
  expect(await screen.findByText(/^Condutor incluído: MARIA DO VOLANTE, .*14/)).toBeOnTheScreen();
});

it('no CT-e Simplificado, a carta só oferece o que ele tem', async () => {
  servidor({ ler: [{ ...autorizada, simplificado: 1 }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Carta de correção' }));
  expect(screen.getByRole('radio', { name: 'Produto da carga' })).toBeTruthy();
  expect(screen.queryByRole('radio', { name: 'Rua do remetente' })).toBeNull(); // o CTeSimp não tem remetente nem destinatário
});

it('com mais de um CT-e, a carta de correção pergunta qual', async () => {
  const outro = { ...cte, numero: 8, chave: '5226'.padEnd(44, '3') };
  const acoes = { ...autorizada.acoes, 'Carta de correção': { ...sim, chaves: [cte.chave, outro.chave] } };
  servidor({ ler: [{ ...autorizada, acoes, documentos: [{ ...cte, numero: 7 }, outro, mdfe] }], corrigir: [autorizada] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Carta de correção' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Observação' }));
  await fireEvent.changeText(screen.getByLabelText('Como é o certo'), 'Galpão 2');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar a carta de correção' }));
  expect(chamadas.some((c) => c.url.includes('corrigir'))).toBe(false); // sem escolher, não sai
  await fireEvent.press(screen.getByRole('radio', { name: /número 8/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar a carta de correção' }));
  expect(chamada('corrigir').corpo).toEqual({ nota: 'NOTA-1', grupo: 'compl', campo: 'xObs', valor: 'Galpão 2', chave: outro.chave });
});

it('nota nova com viagem que ainda tem coleta: manda abrir a Nota, sem encerrar dali', async () => {
  servidor({ mdfe_abertos: [[{ name: 'NOTA-0', origem_municipio: 'Goiânia', destino_municipio: 'Campinas', proxima_coleta: 'Anápolis' }]] });
  await renderRouter('./src/app', { initialUrl: '/nota' });

  expect(await screen.findByText('Falta a coleta em Anápolis')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Descarreguei' })).toBeNull();
  expect(screen.getByRole('link', { name: 'Ver a Nota' })).toBeTruthy();
});

it('nota nova com MDF-e anterior aberto encerra o anterior antes, com confirmação', async () => {
  servidor({ mdfe_abertos: [[{ name: 'NOTA-0', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia' }]], encerrar: [{}] });
  await renderRouter('./src/app', { initialUrl: '/nota' });

  expect(await screen.findByText(/Goiânia para Uberlândia ainda tem o MDF-e aberto/)).toBeTruthy();
  expect(screen.queryByLabelText('Cidade de origem')).toBeNull(); // o formulário espera a confirmação
  expect(screen.getByText('Já descarregou em Uberlândia?')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Ainda não, ver a Nota' })).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: 'Descarreguei' }));

  expect(chamada('encerrar').corpo).toEqual({ nota: 'NOTA-0' });
  expect(chamada('encerrar').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Encerrar-NOTA-0' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE
  expect(await screen.findByLabelText('Cidade de origem')).toBeTruthy();
});

it('MDF-e cancelado e CT-e não: emite um MDF-e novo assinado ou tenta cancelar o CT-e de novo', async () => {
  const meio = {
    ...autorizada, situacao: 'Só CT-e autorizado', averbacao: '123', mdfe_cancelado: 'O MDF-e foi cancelado, mas o CT-e não. Para viajar, emita um MDF-e novo.',
    documentos: [cte, { ...mdfe, situacao: 'Cancelado' }], eventos: [{ name: 'ev1', tipo_evento: '110111', chave: mdfe.chave }],
  };
  const novo = { ...mdfe, chave: '5226'.padEnd(44, '3') };
  servidor({ ler: [meio], emitir: [{ ...meio, situacao: 'Autorizada', mdfe_cancelado: null, documentos: [...meio.documentos, novo] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(/Para viajar, emita um MDF-e novo/)).toBeTruthy();
  expect(screen.queryByLabelText('Cidade de origem')).toBeNull(); // o resto da nota não muda
  expect(screen.getByRole('button', { name: 'Cancelar' })).toBeTruthy(); // o CT-e segue autorizado
  expect(screen.queryByRole('button', { name: 'Descarreguei' })).toBeNull();

  await fireEvent.press(screen.getByRole('button', { name: 'Emitir um MDF-e novo' }));

  const emitir = chamadas.find((c) => c.url.endsWith('emissao.emitir'))!;
  expect(emitir.corpo).toEqual({ nota: 'NOTA-1' });
  expect(emitir.cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Emitir-NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Abrir a Nota' }));
  expect(await screen.findByRole('button', { name: 'Descarreguei' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Emitir um MDF-e novo' })).toBeNull();
});

it('Só CT-e autorizado esperando a averbação (#85) não mostra o MDF-e novo', async () => {
  servidor({ ler: [{ ...autorizada, situacao: 'Só CT-e autorizado', averbacao: null, documentos: [cte] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('O CT-e saiu. Falta a averbação.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Emitir um MDF-e novo' })).toBeNull();
});

it('ao corrigir com o CT-e autorizado, a tela diz o que ainda muda', async () => {
  servidor({ ler: [{ ...autorizada, situacao: 'Só CT-e autorizado', averbacao: '123', motivo_situacao: '663: Percurso errado.', documentos: [cte] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(screen.queryByText(/O CT-e já foi autorizado e não muda/)).toBeNull();
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir os dados' }));
  expect(await screen.findByText(/O CT-e já foi autorizado e não muda/)).toBeTruthy();
});

it('com o CIOT declarado pelo app, a tela não promete mudar o que a ANTT recebeu', async () => {
  servidor({ ler: [{ ...autorizada, situacao: 'Só CT-e autorizado', averbacao: '123', ciot_gerado: 1, motivo_situacao: '663: Percurso errado.', documentos: [cte] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir os dados' }));
  const texto = (await screen.findByText(/O CT-e já foi autorizado e não muda/)).props.children;
  expect(texto).toMatch(/caminhão, motorista, percurso, seguro/);
  expect(texto).not.toMatch(/NCM|CIOT|pagamento/);
});

it('com um MDF-e já na estrada, a tela não promete trocar o caminhão', async () => {
  const sp = { ...mdfe, situacao: 'Rejeitado', chave: '5226'.padEnd(44, '4') };
  servidor({ ler: [{ ...autorizada, situacao: 'Só CT-e autorizado', averbacao: '123', motivo_situacao: '663: Percurso errado.', documentos: [cte, mdfe, sp] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir os dados' }));
  expect((await screen.findByText(/O CT-e já foi autorizado e não muda/)).props.children).not.toMatch(/caminhão/);
});

it('CIOT que a ANTT não deixou cancelar (#89): a tela mostra que ficou aberto e oferece encerrar', async () => {
  const aberta = { ...autorizada, situacao: 'Cancelada', ciot_aberto: 'O CIOT 123456789012 continua aberto na ANTT (A ANTT recusou cancelar: 221).' };
  servidor({ ler: [aberta, { ...aberta, ciot_aberto: null }], encerrar: [{ pedido: 'P1' }], resposta: [{ resultado: { ciot_aberto: null } }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(aberta.ciot_aberto)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Encerrar o CIOT' }));
  const pedido = chamadas.find((c) => c.url.endsWith('ciot.encerrar'))!;
  expect(pedido.corpo).toEqual({ nota: 'NOTA-1' });
  expect(pedido.cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Encerrar CIOT-NOTA-1' });
  await waitFor(() => expect(screen.queryByText(aberta.ciot_aberto)).toBeNull());
  expect(chamadas.some((c) => c.url.endsWith('fila.resposta?pedido=P1'))).toBe(true); // o A1 abre no worker (ADR 0007)
});

it('Já estou liberado confirma a liberação do CNPJ pela Nota, que serve ao Operador da Empresa (#83)', async () => {
  const rejeitada = {
    ...autorizada, situacao: 'Rejeitada', documentos: [],
    passo_a_passo_uf: {
      situacao: 'Sem informação', uf: 'GO', pede_confirmacao: true, aviso: null, de_novo: true,
      passo_a_passo: { uf: 'GO', link: 'https://exemplo.invalid', passos: ['Pedir o credenciamento'], fonte: 'SEFAZ', fonte_em: '2026-12-01' },
    },
  }; // prettier-ignore
  servidor({ ler: [rejeitada] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Já estou liberado' }));

  await waitFor(() => expect(chamadas.find((c) => c.url.endsWith('liberacao.confirmar'))?.corpo).toEqual({ nota: 'NOTA-1' }));
});

it('nota nova só mostra o formulário depois de conferir o MDF-e anterior aberto', async () => {
  let responder: (lista: unknown[]) => void = () => {};
  globalThis.fetch = jest.fn((url: string) =>
    url.includes('mdfe_abertos')
      ? new Promise((ok) => (responder = (lista) => ok({ json: async () => ({ message: lista }) })))
      : Promise.resolve({ json: async () => ({ message: [] }) }),
  ) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/nota' });

  expect(await screen.findByText('Criar nota')).toBeTruthy();
  expect(screen.queryByLabelText('Cidade de origem')).toBeNull(); // sem a resposta, o aviso ainda pode vir

  await act(async () => responder([]));
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE
  expect(await screen.findByLabelText('Cidade de origem')).toBeTruthy();
});

it('coleta em outra cidade (#57): o aviso é do app, e Coletei emite a etapa assinada pelo aparelho', async () => {
  const falta = 'Falta a coleta em Anápolis. Lá, com a carga no caminhão, toque em Coletei: sai o CT-e dela, o MDF-e aberto encerra e sai outro com todos os CT-e e o mesmo CIOT.';
  const etapa1 = { ...autorizada, motivo_situacao: falta, motivo_codigo: 'Falta a coleta', proxima_coleta: 'Anápolis', documentos: [cte, { ...mdfe, grupo: 'SP/1' }] };
  const cte2 = { ...cte, chave: '5226'.padEnd(44, '3') };
  const mdfe2 = { ...mdfe, grupo: 'SP/2', chave: '5226'.padEnd(44, '4') };
  const etapa2 = { ...etapa1, motivo_situacao: null, motivo_codigo: null, proxima_coleta: null, documentos: [cte, { ...etapa1.documentos[1], situacao: 'Encerrado' }, cte2, mdfe2] };
  servidor({ ler: [etapa1], emitir: [etapa2] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(falta)).toBeTruthy();
  expect(screen.queryByText(/Resposta da SEFAZ/)).toBeNull(); // não veio da SEFAZ
  await fireEvent.press(screen.getByRole('button', { name: 'Coletei em Anápolis: emitir' }));

  const emitir = chamadas.find((c) => c.url.endsWith('emissao.emitir'))!;
  expect(emitir.corpo).toEqual({ nota: 'NOTA-1' });
  expect(emitir.cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Emitir-NOTA-1' });
  expect((await screen.findAllByText(/^MDF-e de SP/)).length).toBeGreaterThan(0);
  expect(screen.queryByRole('button', { name: /^Coletei/ })).toBeNull();
});

const aceitaInsucesso = { ...autorizada, acoes: { ...autorizada.acoes, 'Insucesso na entrega': { ...sim, chaves: [cte.chave] } } };

it('o insucesso na entrega usa a hora e a foto de quem preparou a Nota, e some depois de registrado (#111)', async () => {
  const comTentativa = { ...aceitaInsucesso, documentos: [{ ...cte, tentativa_em: '2026-12-30 12:00:00', tentativa_hash: 'abc=' }, mdfe] };
  servidor({ ler: [comTentativa], insucesso: [{ ...comTentativa, acoes: autorizada.acoes, eventos: [{ tipo_evento: '110190', chave: cte.chave }] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Não consegui entregar' }));
  expect(screen.getByText('Você tentou em 30/12/2026, 12h00, como ficou anotado na viagem.')).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Recusaram a carga'));
  await fireEvent.press(screen.getByRole('button', { name: 'Registrar' }));

  await waitFor(() => expect(chamada('insucesso').corpo).toEqual({ nota: 'NOTA-1', chave: cte.chave, motivo: '2' }));
  expect(chamada('insucesso').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Insucesso na entrega-NOTA-1' });
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Não consegui entregar' })).toBeNull()); // um por CT-e
});

it('sem a hora e a foto, o insucesso pede as duas, e o outro motivo pede o texto (#111)', async () => {
  servidor({ ler: [aceitaInsucesso], insucesso: [autorizada] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Não consegui entregar' }));
  await fireEvent.press(screen.getByLabelText('Outro motivo'));
  await fireEvent.press(screen.getByLabelText('Mais cedo'));
  await fireEvent.changeText(screen.getByLabelText('Dia e hora de Brasília (30/12/2026 08:00)'), '30/12/2026 12:00');
  expect(screen.getByRole('button', { name: 'Tirar a foto e registrar' })).toBeDisabled();
  await fireEvent.changeText(screen.getByLabelText('O que aconteceu (de 25 a 250 letras)'), 'A rua estava fechada pela prefeitura.');
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar a foto e registrar' }));

  await waitFor(() => expect(chamada('insucesso').corpo).toEqual({
    nota: 'NOTA-1', chave: cte.chave, motivo: '4', justificativa: 'A rua estava fechada pela prefeitura.', tentativa_em: '2026-12-30 12:00', foto: 'Rk9UTw==',
  }));
});

// Quem decide é o servidor (acoes.alvos): o complementar da Estadia não tem entrega, e a ação não vem.
it('a Nota só da Estadia não oferece o insucesso: o complementar não tem entrega', async () => {
  servidor({ ler: [{ ...autorizada, so_estadia: 1, documentos: [cte] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByRole('button', { name: 'Cancelar' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Não consegui entregar' })).toBeNull();
});

it('Descarreguei é de segurar 1 segundo: o toque curto não encerra; segurar e o leitor de tela encerram', async () => {
  servidor({ ler: [autorizada], encerrar: [{ ...autorizada, situacao: 'Encerrada', acoes: encerrada_, documentos: [cte, { ...mdfe, situacao: 'Encerrado' }] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  const botao = await screen.findByRole('button', { name: 'Descarreguei' });
  expect(screen.getByText('Já descarregou em Uberlândia?')).toBeTruthy();

  // O toque do dedo: aperta, solta e o press chega. Nada sai.
  await fireEvent(botao, 'pressIn');
  await fireEvent(botao, 'pressOut');
  await fireEvent.press(botao);
  expect(chamadas.some((c) => c.url.endsWith('eventos.encerrar'))).toBe(false);

  // Segurando 1 segundo, encerra.
  jest.useFakeTimers();
  await fireEvent(botao, 'pressIn');
  expect(screen.getByText('Continue segurando')).toBeTruthy();
  await act(async () => {
    await jest.advanceTimersByTimeAsync(1000);
  });
  jest.useRealTimers();
  await fireEvent(botao, 'pressOut');
  await fireEvent.press(botao); // o press que chega ao soltar depois de segurar não encerra de novo
  expect(chamadas.filter((c) => c.url.endsWith('eventos.encerrar'))).toHaveLength(1);
  expect(chamada('encerrar').corpo).toEqual({ nota: 'NOTA-1' });
  expect(await screen.findByText('Viagem encerrada')).toBeTruthy();
});

it('a carga de um estado ficou sem MDF-e com o outro já encerrado: a pessoa emite de novo ou, confirmando, encerra sem ela', async () => {
  const falta = {
    ...autorizada, situacao: 'Só CT-e autorizado', averbacao: 'AVERB456', motivo_codigo: 'Recusado', motivo_situacao: 'MDF-e da descarga em SP: 611: Há um MDF-e aberto',
    documentos: [cte, { ...mdfe, grupo: 'MG', situacao: 'Encerrado' }, { ...mdfe, grupo: 'SP', situacao: 'Rejeitado' }],
    acoes: { Encerrar: { pode: true, sem_mdfe: ['SP'] } },
  };
  servidor({ ler: [falta], encerrar: [{ ...falta, situacao: 'Encerrada', acoes: {} }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('Falta o MDF-e da carga para SP')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Descarreguei' })).toBeNull();
  expect(screen.queryByText('Encerrar em outra cidade')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Essa carga não vai mais' }));
  expect(chamadas.filter((c) => c.url.endsWith('eventos.encerrar'))).toHaveLength(0);
  expect(screen.getByText('Encerrar a viagem sem a carga para SP? Depois disso, esta Nota não emite mais o MDF-e dela.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Encerrar a viagem sem ela' }));
  expect(chamada('encerrar').corpo).toEqual({ nota: 'NOTA-1', sem_a_carga: 1 });
  expect(await screen.findByText('Viagem encerrada')).toBeTruthy();
});

it('com a coleta faltando, o Descarreguei pelo leitor de tela abre a confirmação antes de encerrar', async () => {
  servidor({ ler: [{ ...autorizada, proxima_coleta: 'Anápolis' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent(await screen.findByRole('button', { name: 'Descarreguei' }), 'accessibilityAction', { nativeEvent: { actionName: 'activate' } });

  expect(await screen.findByText('Falta a coleta em Anápolis. Encerrar a viagem sem ela?')).toBeTruthy();
  expect(chamadas.some((c) => c.url.endsWith('eventos.encerrar'))).toBe(false);
});

it('a Nota emitida mostra os Dados da Nota e o prazo do Cancelar; encerrada, sem QR e com Criar outra nota', async () => {
  const quando = { autorizado_em: '2026-12-25 14:03:11.000000', qrcode: 'https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode?chMDFe=1' };
  const emitida = {
    ...autorizada, acoes: { ...autorizada.acoes, Cancelar: { ...sim, ate: '2026-12-26 14:03:11.000000' } }, origem_uf: 'GO', destino_uf: 'MG', valor_frete: 6000, toma: '0', produto: 'Soja', peso: 32000,
    participantes: [{ papel: 'Remetente', nome: 'Fábrica Lima' }],
    documentos: [{ ...cte, ...quando, numero: 12 }, { ...mdfe, ...quando, numero: 7 }],
  };
  servidor({ ler: [emitida] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('Dados da Nota')).toBeTruthy();
  expect(screen.getAllByText('Fábrica Lima')[0]).toBeTruthy();
  expect(screen.getAllByText('Número 12, às 14h03')).toHaveLength(1);
  expect(screen.getByText('Só dá antes de o caminhão sair. Limite: 26/12/2026, 14h03.')).toBeTruthy();
  expect(screen.getByText(/Mostre na fiscalização/)).toBeTruthy();
  expect(screen.getByRole('tab', { name: 'MDF-e' })).toBeTruthy();

  const outras = { ...emitida, documentos: [{ ...cte, ...quando, numero: 8, grupo: '1', chave: 'C1' }, { ...cte, ...quando, numero: 9, grupo: '2', chave: 'C2' }, { ...mdfe, ...quando, numero: 3, grupo: 'MG', chave: 'M1' }, { ...mdfe, ...quando, numero: 4, grupo: 'SP', chave: 'M2' }] };
  servidor({ ler: [outras] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await screen.findByText('Dados da Nota');
  expect(screen.getAllByRole('tab').map((x) => x.props.accessibilityLabel)).toEqual(['MDF-e MG, número 3', 'MDF-e SP, número 4', 'Entrega 1, CT-e 8', 'Entrega 2, CT-e 9']);
  await fireEvent.press(screen.getByRole('tab', { name: 'Entrega 2, CT-e 9' }));
  expect(screen.getByText('QR do CT-e 9, da entrega 2')).toBeTruthy();

  const encerrada = { ...emitida, situacao: 'Encerrada', acoes: encerrada_, documentos: [emitida.documentos[0], { ...emitida.documentos[1], situacao: 'Encerrado' }] };
  servidor({ ler: [encerrada] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('Dados da Nota')).toBeTruthy();
  expect(screen.queryByText(/Mostre na fiscalização/)).toBeNull(); // o MDF-e encerrado não vale mais na estrada
  expect(screen.getByRole('link', { name: 'Criar outra nota' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull();
  expect(screen.getByText('Não cancela mais')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Carta de correção' })).toBeTruthy();
});

it('não conseguiu entregar: escolhe o motivo, tira a foto e registra; por engano, cancela o registro', async () => {
  // acoes e corpo como em rota/emissor/acoes.py e eventos.insucesso (TestInsucesso).
  const antes = { ...autorizada, acoes: { ...autorizada.acoes, 'Insucesso na entrega': { ...sim, chaves: [cte.chave] } } };
  const depois = { ...autorizada, acoes: { ...autorizada.acoes, 'Cancelar insucesso': { ...sim, chaves: [cte.chave] } } };
  servidor({ ler: [antes], insucesso: [depois], cancelar_insucesso: [antes] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Não consegui entregar' }));
  expect(screen.getByRole('button', { name: 'Tirar a foto e registrar' })).toBeDisabled();
  await fireEvent.press(screen.getByRole('radio', { name: 'Recusaram a carga' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Mais cedo' }));
  await fireEvent.changeText(screen.getByLabelText(/^Dia e hora de Brasília/), '30/12/2026 08:00');
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar a foto e registrar' }));
  expect(chamada('insucesso').corpo).toEqual({ nota: 'NOTA-1', chave: cte.chave, motivo: '2', foto: 'Rk9UTw==', tentativa_em: '2026-12-30 08:00' });
  expect(chamada('insucesso').cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Insucesso na entrega-NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Cancelar o registro da entrega' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Cancelar o registro' }));
  expect(chamada('cancelar_insucesso').corpo).toEqual({ nota: 'NOTA-1', chave: cte.chave });
});

it('um CT-e só para várias entregas: a pessoa marca qual não deu certo', async () => {
  const entregas = [{ nfes: '1111,2222', descarga_municipio: 'Uberlândia', descarga_uf: 'MG' }, { nfes: '3333', descarga_municipio: 'Uberaba', descarga_uf: 'MG' }];
  const antes = { ...autorizada, simplificado: 1, entregas, acoes: { ...autorizada.acoes, 'Insucesso na entrega': { ...sim, chaves: [cte.chave] } } };
  servidor({ ler: [antes], insucesso: [antes] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Não consegui entregar' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Recusaram a carga' }));
  expect(screen.getByRole('button', { name: 'Tirar a foto e registrar' })).toBeDisabled();
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Uberlândia (MG)' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar a foto e registrar' }));
  expect(chamada('insucesso').corpo).toMatchObject({ chave: cte.chave, motivo: '2', nfes: ['1111', '2222'] });
});

it('um CT-e por entrega: pergunta pelo nome de quem recebe, e depois do registro a tela não festeja a Nota de novo', async () => {
  const [um, dois] = ['1', '2'].map((grupo) => ({ ...cte, grupo, autorizado_em: '2026-12-30 08:00:00', chave: '5226'.padEnd(44, `${Number(grupo) + 4}`) }));
  const nota = {
    ...autorizada, documentos: [um, dois, { ...mdfe, grupo: 'MG', autorizado_em: '2026-12-30 08:01:00' }],
    acoes: { ...autorizada.acoes, 'Insucesso na entrega': { ...sim, chaves: [um.chave, dois.chave] } },
    participantes: [{ papel: 'Destinatário', documento: '1', nome: 'LOJA UM' }, { papel: 'Destinatário', documento: '2', nome: 'LOJA DOIS' }],
    entregas: [{ destinatario: '1', descarga_municipio: 'Uberlândia', descarga_uf: 'MG' }, { destinatario: '2', descarga_municipio: 'Uberlândia', descarga_uf: 'MG' }],
  };
  servidor({ ler: [nota, nota], insucesso: [{ ...nota, situacao: 'Emitindo', acoes: {} }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findAllByText(/CT-e da entrega 2/)).toBeTruthy();
  expect(screen.queryByText(/CT-e de [12]/)).toBeNull();

  await fireEvent.press(screen.getByRole('button', { name: /^Não consegui entregar/ }));
  await fireEvent.press(screen.getByRole('radio', { name: 'LOJA DOIS, Uberlândia (MG)' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Recusaram a carga' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar a foto e registrar' }));
  await waitFor(() => expect(chamada('insucesso').corpo).toMatchObject({ chave: dois.chave }));
  await waitFor(() => expect(chamadas.filter((c) => c.url.includes('.ler')).length).toBeGreaterThan(1), { timeout: 8000 });
  expect(await screen.findByRole('button', { name: /^Não consegui entregar/ })).toBeTruthy();
  expect(screen.queryByText('Autorizada. O caminhão pode sair.')).toBeNull();
}, 15000);

it('com a chegada anotada na viagem do Frete, não pede a hora nem a foto de novo', async () => {
  const documentos = autorizada.documentos.map((d) => (d.chave === cte.chave ? { ...d, tentativa_em: '2026-12-30 08:00:00', tentativa_hash: 'aGFzaA==' } : d));
  const antes = { ...autorizada, documentos, acoes: { ...autorizada.acoes, 'Insucesso na entrega': { ...sim, chaves: [cte.chave] } } };
  servidor({ ler: [antes], insucesso: [antes] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Não consegui entregar' }));
  expect(screen.getByText(/Você tentou em 30\/12\/2026, 08h00/)).toBeTruthy();
  expect(screen.queryByRole('radio', { name: 'Mais cedo' })).toBeNull();
  await fireEvent.press(screen.getByRole('radio', { name: 'Recusaram a carga' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Registrar' }));
  expect(chamada('insucesso').corpo).toEqual({ nota: 'NOTA-1', chave: cte.chave, motivo: '2' });
});
