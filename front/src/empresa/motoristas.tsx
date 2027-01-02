// Os motoristas da frota: a lista, a ficha de cada um, com o convite para o app, e a tela de adicionar.
import { useState } from 'react';

import { chamar } from '../api';
import { ComPergunta } from '../com-pergunta';
import { Botao, Campo } from '../componentes';
import { Conferir, type Item } from '../confira';
import * as br from '../formatos';
import { porque } from '../mensagem';
import { Aviso, botoes, comQuebra, Dados, Marcar, Placa, Selo, Texto, Titulo, useLargo } from '../pecas';
import { API, campoDoErro, Ficha, ListaComFicha, Recados, useAgir, useVoltar, type Linha, type Minha } from './comum';

const VER = 'motoristas';
const NO_APP = 'No app, o motorista vê só as viagens em que dirige e encerra o MDF-e. Ele não vê o certificado nem as outras Notas.';
const digitos = (v: unknown) => String(v ?? '').replace(/\D/g, '');

const SeloDoAcesso = ({ acesso }: { acesso: unknown }) =>
  acesso === 'Ativo' ? <Selo texto="Usa o app" tom="ok" /> : acesso ? <Selo texto="Convidado" tom="aviso" /> : <Selo texto="Sem o app" tom="neutro" icone="smartphone" />;

const CAMPOS = { cpf: /CPF/, celular: /celular/i, email: /e-?mail/i, nome: /nome/i };

/** Só o que o MDF-e pede e o app não tem de onde puxar: nome e CPF. O e-mail entra com o convite, e o celular na ficha. */
function Adicionar() {
  const voltar = useVoltar();
  const [valor, setValor] = useState<Record<string, string>>({ nome: '', cpf: '', email: '' });
  const [convidar, setConvidar] = useState(false);
  const { agir, erro, agindo } = useAgir(VER);
  const [semEmail, setSemEmail] = useState(false);
  const onde = campoDoErro(erro, CAMPOS);
  const campo = (rotulo: string, nome: keyof typeof CAMPOS, resto: Partial<Parameters<typeof Campo>[0]> = {}) => (
    <Campo rotulo={rotulo} valor={valor[nome]} mudar={(v) => setValor((antes) => ({ ...antes, [nome]: v }))} erro={onde === nome ? erro : undefined} {...resto} />
  );
  const doCpf = (m: Minha) => m.motoristas?.find((x) => digitos(x.cpf) === digitos(valor.cpf))?.name;

  const salvar = async () => {
    const falta = convidar && !valor.email.trim();
    setSemEmail(falta);
    if (falta) return;
    const deuCerto = await agir(
      async () => {
        const lida: Minha = await chamar(`${API}salvar_motorista`, { nome: valor.nome, cpf: valor.cpf, ...(convidar ? { email: valor.email } : {}) });
        if (!convidar) return;
        // O cadastro já está salvo: se só o convite falhar, a pessoa não digita tudo de novo.
        return chamar(`${API}convidar_motorista`, { motorista: doCpf(lida), email: valor.email }).then(
          () => undefined,
          (e) => ({ aviso: `Motorista salvo, mas o convite não saiu: ${porque(e)}` }),
        );
      },
      convidar ? 'Motorista salvo. O convite foi para o e-mail dele.' : 'Motorista salvo.',
      { novo: doCpf },
    );
    if (deuCerto) voltar(VER);
  };

  return (
    <Ficha titulo="Adicionar motorista">
      <Texto apoio>Quem dirige os caminhões da Empresa. O autônomo com caminhão e RNTRC próprios não entra aqui: mande a ele uma Nota preparada.</Texto>
      {campo('Nome do motorista', 'nome', { autoCorrect: false })}
      {campo('CPF do motorista', 'cpf', { formato: 'cpf' })}
      <Marcar texto="Já mandar o convite para o app" marcado={convidar} mudar={setConvidar} />
      {convidar ? campo('E-mail do motorista', 'email', { keyboardType: 'email-address', autoCapitalize: 'none', ...(semEmail && !valor.email.trim() ? { erro: 'Para convidar, informe o e-mail: o código vai para ele.' } : {}) }) : null}
      {convidar ? <Texto apoio>Os PDFs da viagem vão para este e-mail. O DACTE, que vai com a carga, mostra o valor do frete.</Texto> : null}
      {onde ? null : <Aviso texto={erro} />}
      <Botao e={botoes} ocupado={agindo} texto="Salvar motorista" acao={salvar} />
    </Ficha>
  );
}

/** Os dados do motorista na ficha: tocar no valor edita ali mesmo. */
function DadosDoMotorista({ m, titulo }: { m: Linha; titulo?: string }) {
  const [valor, setValor] = useState<Record<string, string>>(() => Object.fromEntries(Object.keys(CAMPOS).map((c) => [c, String(m[c] ?? '')])));
  const { agir, erro, agindo } = useAgir(`${VER}/${m.name}`);
  const onde = campoDoErro(erro, CAMPOS);
  const item = (id: keyof typeof CAMPOS, rotulo: string, texto: string, resto: Partial<Parameters<typeof Campo>[0]> = {}): Item => ({
    id, rotulo, texto, mudou: valor[id] !== String(m[id] ?? ''),
    campo: (aoTocar) => <Campo rotulo={rotulo} valor={valor[id]} mudar={(v) => setValor((antes) => ({ ...antes, [id]: v }))} erro={onde === id ? erro : undefined} autoFocus={aoTocar} {...resto} />,
  });
  return (
    <Conferir
      titulo={titulo} erro={erro} erroEm={onde} agindo={agindo} texto="Salvar motorista"
      salvar={() => agir(() => chamar(`${API}salvar_motorista`, { ...valor, motorista: m.name }), 'Motorista salvo.')}
      itens={[
        item('nome', 'Nome do motorista', br.nomeDePessoa(valor.nome), { autoCorrect: false }),
        item('cpf', 'CPF do motorista', br.documento(valor.cpf), { formato: 'cpf' }),
        item('celular', 'Celular (WhatsApp)', valor.celular && br.telefone(valor.celular), { formato: 'celular' }),
        item('email', 'E-mail do motorista', valor.email, { keyboardType: 'email-address', autoCapitalize: 'none' }),
      ]}
    />
  );
}

function FichaDoMotorista({ m, gestor }: { m: Linha; gestor: boolean }) {
  const nome = br.nomeDePessoa(String(m.nome));
  const tela = `${VER}/${m.name}`;
  const { agir, erro, agindo } = useAgir(`${tela}/app`); // o recado aparece junto do botão que o causou
  const voltar = useVoltar();
  const largo = useLargo();
  const [email, setEmail] = useState('');
  const noEmail = campoDoErro(erro, { email: /e-?mail/i });
  return (
    <>
      {gestor ? (
        <>
          {largo ? null : <Titulo>{nome}</Titulo>}
          <Recados em={tela} />
          <DadosDoMotorista key={JSON.stringify([m.nome, m.cpf, m.celular, m.email])} m={m} titulo={largo ? nome : undefined} />
        </>
      ) : (
        <Ficha titulo={nome}>
          <SeloDoAcesso acesso={m.acesso} />
          <Dados linhas={[['CPF', br.documento(String(m.cpf))], ['Celular', m.celular ? br.telefone(String(m.celular)) : 'Não informado'], ['E-mail', String(m.email || 'Não informado')]]} />
        </Ficha>
      )}
      {gestor ? (
        <>
          <Placa titulo="App do motorista" ao_lado={<SeloDoAcesso acesso={m.acesso} />}>
            <Texto>{m.acesso === 'Ativo' ? 'Vê as próprias viagens no app.' : m.acesso ? <>Convidado. O código foi para {comQuebra(String(m.email ?? ''))}.</> : NO_APP}</Texto>
            {m.acesso === 'Ativo' ? null : (
              <>
                {m.email ? null : <Campo rotulo="E-mail do motorista" valor={email} mudar={setEmail} keyboardType="email-address" autoCapitalize="none" erro={noEmail && erro} />}
                <Botao
                  e={botoes}
                  ocupado={agindo}
                  nome={m.acesso ? `Mandar outro código a ${nome}` : `Convidar ${nome} para o app`}
                  texto={m.acesso ? 'Mandar outro código' : 'Convidar para o app'}
                  acao={() => agir(() => chamar(`${API}convidar_motorista`, { motorista: m.name, email: m.email || email }), 'Convite enviado por e-mail.')}
                />
              </>
            )}
            {noEmail && !m.email ? null : <Aviso texto={erro} />}
            <Recados em={`${tela}/app`} />
          </Placa>
          <Placa>
            {m.acesso ? (
              <ComPergunta botao nome={`Tirar o acesso de ${nome}`} texto="Tirar o acesso" depois="Ele deixa de ver as viagens na hora, também as antigas." acao={() => agir(() => chamar(`${API}tirar_acesso`, { motorista: m.name }), 'Acesso tirado.')} />
            ) : null}
            <ComPergunta botao
              nome={`Remover ${nome}`}
              texto="Remover motorista"
              depois="O motorista sai da frota."
              acao={async () => void ((await agir(() => chamar(`${API}remover_da_frota`, { doctype: 'Motorista', nome: m.name }), 'Motorista removido.', { em: VER })) && voltar(VER))}
            />
          </Placa>
        </>
      ) : null}
    </>
  );
}

/** O dono que também dirige entra com um toque: o nome é o do certificado e o CPF é o da conta. */
function EuDirijo() {
  const { agir, erro, agindo } = useAgir(VER);
  return (
    <>
      <Botao e={botoes} secundario ocupado={agindo} texto="Eu também dirijo" acao={() => agir(() => chamar(`${API}eu_dirijo`, {}), 'Você entrou nos motoristas.')} />
      <Aviso texto={erro} />
    </>
  );
}

export function Motoristas({ minha, gestor, qual }: { minha: Minha; gestor: boolean; qual?: string }) {
  return (
    <ListaComFicha
      ver={VER}
      qual={qual}
      titulo="Motoristas"
      ajuda={`Toque em um motorista para abrir a ficha. ${NO_APP}`}
      vazio="Com o motorista cadastrado, você o escolhe na Nota e ele recebe os PDFs da viagem."
      procurar="Procurar motorista"
      antes={gestor && !minha.eu?.dirige ? <EuDirijo /> : null}
      adicionar={gestor ? { texto: 'Adicionar motorista', tela: <Adicionar key="novo" /> } : undefined}
      itens={(minha.motoristas ?? []).map((m) => ({
        id: m.name,
        titulo: br.nomeDePessoa(String(m.nome)),
        selo: <SeloDoAcesso acesso={m.acesso} />,
        procura: `${digitos(m.cpf)} ${digitos(m.celular)}`,
        ficha: <FichaDoMotorista key={m.name} m={m} gestor={gestor} />,
      }))}
    />
  );
}
