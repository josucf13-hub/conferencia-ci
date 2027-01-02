import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

const janela = new EventTarget(); // o `online` do navegador, que o Jest do celular não tem
Object.assign(globalThis, { addEventListener: janela.addEventListener.bind(janela), removeEventListener: janela.removeEventListener.bind(janela) });

jest.mock('../src/aparelho', () => ({ chavePublica: async () => 'CHAVE' }));

// Formatos de rota/frete/entidade.py (rota/frete/test_entidade.py).
const nada = { caminhoneiros: null, empresas: null, cargas: null, fretes: null };
const membro = { name: 'm1', nome: 'ZE DA ESTRADA', cpf: '***.456.789-**', caminho: 'Certificado próprio', situacao: 'Aprovado', desde: '2026-12-20 10:00:00' };
const painel = {
  entidade: 'Entidade A', raiz: true, cnta: false, link: 'https://app.test/emissor/entrar?entidade=abc', percentual: 4, teto: 10, recebe: true, cria_abaixo: true,
  rede: [{ entidade: 'Entidade B', nivel: 1, percentual: 3, recebe: false, termo: false, admin: true, membros: null }],
  membros: [membro], empresas: [], motivos: ['Uso indevido de um benefício'],
  indicadores: { mes: '11/2026', minimo: 5, entidade: { ...nada, caminhoneiros: 15 }, abaixo: nada },
};
const chamadas: { url: string; corpo?: unknown }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const dada = respostas[url.split('?')[0].split('.').pop() as string];
    const resposta = typeof dada === 'function' ? await dada(url) : dada;
    return { json: async () => (resposta?.falha ? { _server_messages: JSON.stringify([JSON.stringify({ message: resposta.falha })]) } : { message: resposta }) };
  }) as unknown as typeof fetch;
}
const vezes = (metodo: string) => chamadas.filter((c) => c.url.split('?')[0].endsWith(`.${metodo}`)).length;
const ir = async () => act(async () => router.push('/contadores'));
const voltar = async () => act(async () => router.back());
const corpo = (metodo: string) => chamadas.find((c) => c.url.endsWith(metodo))?.corpo;

it('o admin aceita o convite e, antes do termo, só vê o termo', async () => {
  servidor({
    minhas: { convites: [{ name: 'c1', entidade: 'Entidade B' }], entidades: [] }, aceitar: { convites: [], entidades: ['Entidade B'] },
    painel: { entidade: 'Entidade B', termo: { versao: 'v1', itens: ['Texto do termo.'] } }, aceitar_termo: { ...painel, entidade: 'Entidade B' },
  });
  await renderRouter('./src/app', { initialUrl: '/entidade' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Aceitar o convite de Entidade B' }));
  expect(await screen.findByText('1. Texto do termo.')).toBeTruthy();
  expect(screen.queryByText('Membros')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar o termo da rede' }));
  expect(await screen.findByText('Membros')).toBeTruthy();
  expect(corpo('aceitar_termo')).toEqual({ entidade: 'Entidade B', versao: 'v1' });
});

it('mostra números arredondados, poucos como menos de 5, e suspende com motivo da lista', async () => {
  servidor({ minhas: { convites: [], entidades: ['Entidade A'] }, painel, suspender: { ...painel, membros: [{ ...membro, situacao: 'Suspenso' }] } });
  await renderRouter('./src/app', { initialUrl: '/entidade' });

  expect(await screen.findByText('cerca de 15', { exact: false })).toBeTruthy();
  expect(screen.getAllByText('menos de 5', { exact: false }).length).toBeGreaterThan(3);
  await fireEvent.press(screen.getByRole('button', { name: 'Suspender ZE DA ESTRADA' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Uso indevido de um benefício' }));
  await fireEvent.changeText(screen.getByLabelText('O que aconteceu (a pessoa lê este texto)'), 'Fato fictício');
  await fireEvent.press(screen.getByRole('button', { name: 'Suspender os benefícios' }));
  expect(await screen.findByText('Benefícios: Suspenso')).toBeTruthy();
  expect(corpo('suspender')).toEqual({ entidade: 'Entidade A', membro: 'm1', motivo: 'Uso indevido de um benefício', descricao: 'Fato fictício' });
});

it.each(['Caminhoneiro', 'Gestor'])('o membro suspenso lê o motivo e o que continua, e recorre, também depois de virar Empresa: %s', async (papel) => {
  const suspensao = { name: 's1', motivo: 'Uso indevido de um benefício', descricao: 'Fato fictício.', situacao: 'Sem recurso', recurso_ate: '2027-01-01', pode_recorrer: true };
  const continua = 'Você continua trabalhando normal: Frete, Candidatura e emissão não mudam.';
  servidor({
    entrar: { papel, apto: true, validacoes: [], ...(papel === 'Caminhoneiro' ? { entidade: 'Entidade A' } : {}), entidade_situacao: 'Suspenso' }, meus_bloqueios: [], minhas_denuncias: [],
    minha: { suspensao, continua }, recorrer: { continua, suspensao: { ...suspensao, situacao: 'Aberta', pode_recorrer: false, decidir_ate: '2027-01-08 23:59:59' } },
  });
  await renderRouter('./src/app', { initialUrl: '/frete' });

  expect(await screen.findByText(continua)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Seu recurso contra a Entidade'), 'Não fui eu.');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar recurso contra a Entidade' }));
  expect(await screen.findByText(/Recurso enviado\. A plataforma decide até 08\/01\/2027/)).toBeTruthy();
  expect(corpo('recorrer')).toEqual({ suspensao: 's1', texto: 'Não fui eu.' });
});

it('o número que o servidor esconde aparece como escondido, com quem falta atrás dele', async () => {
  // rota/frete/entidade.py, _contar: Cargas se contam pelas Empresas, e Fretes, pelos Caminhoneiros. Pode haver 100 Cargas de 4 Empresas.
  servidor({ minhas: { convites: [], entidades: ['Entidade A'] }, painel });
  await renderRouter('./src/app', { initialUrl: '/entidade' });

  const desta = within(await screen.findByLabelText('Desta Entidade'));
  expect(desta.getByText('cerca de 15')).toBeTruthy();
  expect(desta.getAllByText('Escondido')).toHaveLength(3);
  expect(desta.getByText('São menos de 5 Empresas')).toBeTruthy();
  expect(desta.getByText('Menos de 5 Empresas publicaram')).toBeTruthy();
  expect(desta.getByText('Menos de 5 Caminhoneiros fecharam')).toBeTruthy();
  expect(desta.queryByText('0')).toBeNull();
});

it('o pedido de entrada vem antes de tudo, com o prazo, e a resposta tira ele de lá', async () => {
  const pedido = { ...membro, name: 'm2', nome: 'ANA DO CAMINHAO', situacao: null };
  servidor({
    minhas: { convites: [], entidades: ['Entidade A'] }, painel: { ...painel, membros: [pedido, membro] },
    responder: { ...painel, membros: [{ ...pedido, situacao: 'Aprovado' }, membro] },
  });
  await renderRouter('./src/app', { initialUrl: '/entidade' });

  expect(await screen.findByText('1 pedido espera você')).toBeTruthy();
  expect(screen.getByText('Sem resposta até 22/12/2026 10:00, é aprovado sozinho.')).toBeTruthy(); // pediu em 20/12, às 10:00
  const tela = JSON.stringify(screen.toJSON());
  expect(tela.indexOf('ANA DO CAMINHAO')).toBeLessThan(tela.indexOf('Indicadores'));
  expect(screen.getAllByText('ANA DO CAMINHAO')).toHaveLength(1);
  expect(screen.getByRole('button', { name: 'Recusar ANA DO CAMINHAO' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Aprovar ANA DO CAMINHAO' }));
  expect(await screen.findByText('Benefícios aprovados.')).toBeTruthy();
  expect(screen.queryByText('1 pedido espera você')).toBeNull();
  expect(screen.getByRole('button', { name: 'Suspender ANA DO CAMINHAO' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^Recusar / })).toBeNull(); // aprovado só sai por suspensão, com motivo e recurso
  expect(corpo('responder')).toEqual({ entidade: 'Entidade A', membro: 'm2', aprovar: 1 });
});

it('a recusa do servidor guarda o que foi digitado, e só o que deu certo limpa e fecha', async () => {
  servidor({
    minhas: { convites: [], entidades: ['Entidade A'] }, painel, criar_abaixo: { falha: 'Já existe uma Entidade com este nome.' },
    suspender: { ...painel, membros: [{ ...membro, situacao: 'Suspenso' }] }, retirar_suspensao: painel,
  });
  await renderRouter('./src/app', { initialUrl: '/entidade' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Criar Entidade abaixo' }));
  await fireEvent.changeText(screen.getByLabelText('Nome da Entidade'), 'Entidade B');
  await fireEvent.press(screen.getByRole('button', { name: 'Criar e convidar' }));
  expect(await screen.findByText('Já existe uma Entidade com este nome.')).toBeTruthy();
  expect(screen.getByLabelText('Nome da Entidade').props.value).toBe('Entidade B');

  await fireEvent.press(screen.getByRole('button', { name: 'Suspender ZE DA ESTRADA' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Suspender os benefícios' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Retirar a suspensão de ZE DA ESTRADA' }));
  expect(await screen.findByText('Suspensão retirada.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Suspender os benefícios' })).toBeNull();
});

it('ao voltar para a tela, lê de novo a Entidade escolhida, e a leitura velha não desfaz a resposta', async () => {
  const pedido = { ...membro, name: 'm2', nome: 'ANA DO CAMINHAO', situacao: null };
  const da = (entidade: string) => ({ ...painel, entidade, membros: [pedido] });
  const respostas: Record<string, unknown> = {
    minhas: { convites: [], entidades: ['Entidade A', 'Entidade B'] }, contadores: [],
    painel: (url: string) => da(decodeURIComponent(url.split('entidade=')[1])), responder: { ...da('Entidade A'), membros: [{ ...pedido, situacao: 'Aprovado' }] },
  };
  servidor(respostas);
  await renderRouter('./src/app', { initialUrl: '/entidade' });
  await fireEvent.press(await screen.findByRole('radio', { name: 'Entidade A' }));
  await waitFor(() => expect(screen.getByRole('heading', { name: 'Entidade A' })).toBeTruthy());

  await fireEvent.press(screen.getByRole('button', { name: 'Criar Entidade abaixo' }));
  await fireEvent.changeText(screen.getByLabelText('Nome da Entidade'), 'Grupo C');
  await ir();
  let chega = (_: unknown) => {};
  respostas.painel = () => new Promise((pronto) => (chega = pronto));
  const antes = vezes('painel');
  await voltar();
  await waitFor(() => expect(vezes('painel')).toBeGreaterThan(antes));
  expect(chamadas.at(-1)!.url).toContain('entidade=Entidade%20A');
  await fireEvent.press(screen.getByRole('button', { name: 'Aprovar ANA DO CAMINHAO' }));
  expect(await screen.findByText('Benefícios aprovados.')).toBeTruthy();
  await act(async () => chega(da('Entidade A'))); // lida antes da resposta
  expect(screen.queryByText('1 pedido espera você')).toBeNull();
  expect(screen.getByLabelText('Nome da Entidade').props.value).toBe('Grupo C');
});

it('quem deixou de administrar não continua vendo os membros', async () => {
  const respostas: Record<string, unknown> = { minhas: { convites: [], entidades: ['Entidade A'] }, painel, contadores: [] };
  servidor(respostas);
  await renderRouter('./src/app', { initialUrl: '/entidade' });
  expect(await screen.findByText('ZE DA ESTRADA')).toBeTruthy();
  await ir();
  respostas.minhas = { convites: [], entidades: [] };
  await voltar();
  expect(await screen.findByText('Você não administra nenhuma Entidade')).toBeTruthy();
  expect(screen.queryByText('ZE DA ESTRADA')).toBeNull();
});

it('sem resposta do servidor, oferece tentar de novo; com o Frete desligado, só o aviso', async () => {
  const respostas: Record<string, unknown> = { minhas: { convites: [], entidades: ['Entidade A'] }, painel: { falha: 'O servidor não respondeu.' } };
  servidor(respostas);
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/entidade' });
  expect(await screen.findByText('O servidor não respondeu.')).toBeTruthy();
  respostas.painel = painel;
  await fireEvent.press(screen.getByRole('button', { name: 'Tentar de novo' }));
  expect(await screen.findByText('Indicadores')).toBeTruthy();
  await unmount();

  servidor({ minhas: { convites: [], entidades: ['Entidade A'] }, painel: { falha: 'O Frete ainda não está aberto.' } });
  await renderRouter('./src/app', { initialUrl: '/entidade' });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('button')).toHaveLength(0);
  expect(screen.queryAllByRole('radio')).toHaveLength(0);
});

it('copia o link de convite e diz que copiou', async () => {
  const writeText = jest.fn(async () => {});
  Object.assign(globalThis.navigator, { clipboard: { writeText } });
  servidor({ minhas: { convites: [], entidades: ['Entidade A'] }, painel });
  await renderRouter('./src/app', { initialUrl: '/entidade' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Copiar o link' }));
  expect(await screen.findByText('Link copiado.')).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith('https://app.test/emissor/entrar?entidade=abc');
  Reflect.deleteProperty(globalThis.navigator, 'clipboard');
});

it('com muitos membros, mostra de 10 em 10 e acha pelo nome', async () => {
  const membros = Array.from({ length: 23 }, (_, i) => ({ ...membro, name: `m${i}`, nome: `PESSOA ${String(i + 1).padStart(2, '0')}` }));
  servidor({ minhas: { convites: [], entidades: ['Entidade A'] }, painel: { ...painel, membros: [...membros, { ...membro, name: 'j', nome: 'JOÃO LIMA' }] } });
  await renderRouter('./src/app', { initialUrl: '/entidade' });

  expect(await screen.findByText('PESSOA 10')).toBeTruthy();
  expect(screen.queryByText('PESSOA 11')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Ver mais 10 membros' }));
  expect(screen.getByText('PESSOA 20')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Ver mais 4 membros' })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Buscar pelo nome'), 'joao');
  expect(screen.getByText('JOÃO LIMA')).toBeTruthy();
  expect(screen.queryByText('PESSOA 10')).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Buscar pelo nome'), 'zzz');
  expect(screen.getByText('Ninguém com esse nome. Confira ou limpe a busca.')).toBeTruthy();
});

it('quando o sinal volta, o suspenso lê a decisão da plataforma', async () => {
  const suspensao = { name: 's1', motivo: 'Uso indevido de um benefício', descricao: 'Fato fictício.', situacao: 'Aberta', recurso_ate: '2027-01-01', decidir_ate: '2027-01-08 23:59:59', pode_recorrer: false };
  const respostas: Record<string, unknown> = {
    entrar: { papel: 'Caminhoneiro', apto: true, validacoes: [], entidade: 'Entidade A', entidade_situacao: 'Suspenso' }, meus_bloqueios: [], minhas_denuncias: [],
    minha: { continua: 'Você continua trabalhando.', suspensao },
  };
  servidor(respostas);
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText(/Recurso enviado/)).toBeTruthy();
  respostas.minha = { continua: 'Você continua trabalhando.', suspensao: { ...suspensao, situacao: 'Mantida', resposta: 'O uso foi comprovado.' } };
  await act(async () => void janela.dispatchEvent(new Event('online')));
  expect(await screen.findByText('A plataforma manteve a suspensão. O uso foi comprovado.')).toBeTruthy();
});

it('com dois convites, só o primeiro tem o botão cheio; o percentual sai com vírgula', async () => {
  servidor({ minhas: { convites: [{ name: 'c1', entidade: 'Entidade B' }, { name: 'c2', entidade: 'Entidade C' }], entidades: ['Entidade A'] }, painel: { ...painel, percentual: 2.5 } });
  await renderRouter('./src/app', { initialUrl: '/entidade' });
  const cheio = async (qual: string) => [(await screen.findByRole('button', { name: `Aceitar o convite de ${qual}` })).props.style].flat(5).some((x) => x?.backgroundColor);
  expect([await cheio('Entidade B'), await cheio('Entidade C')]).toEqual([true, false]);
  expect(await screen.findByText(/Repasse desta Entidade: 2,5%/)).toBeTruthy();
});
