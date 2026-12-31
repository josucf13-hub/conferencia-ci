// "Não consegui entregar" (#111): o evento de insucesso do CT-e, que não encerra nem cancela nada, e o cancelamento dele, para quem
// registrou por engano. Sai com a foto: a SEFAZ recebe um código dela, e o app não a guarda.
import { useState } from 'react';
import { Text, View } from 'react-native';

import { escolherArquivo } from '../arquivo';
import { Botao, Campo, Escolha } from '../componentes';
import { doEstado } from './documentos';
import { useEstilos, type Documento, type Nota } from './comum';
import { paraOnde } from './entregas';
import { dataHora, Marcar } from '../pecas';

export const INSUCESSO = 'Insucesso na entrega';
export const CANCELAR_INSUCESSO = 'Cancelar insucesso';
const MOTIVOS = { '1': 'Não achei quem recebe', '2': 'Recusaram a carga', '3': 'O endereço não existe', '4': 'Outro motivo' };
const LADO = 1280; // a foto inteira da câmera pesa demais para o sinal da estrada

/** A foto em base64, menor do que saiu da câmera. undefined se a pessoa desistiu. */
async function fotografar() {
  const foto = await escolherArquivo('image/*'); // no app instalado, o seletor não dá o base64: quem lê é o arquivo.native.ts
  if (!foto) return undefined;
  let imagem = foto.base64;
  if (foto.arquivo && typeof createImageBitmap === 'function') {
    const original = await createImageBitmap(foto.arquivo);
    const escala = Math.min(1, LADO / Math.max(original.width, original.height));
    const tela = document.createElement('canvas');
    [tela.width, tela.height] = [original.width * escala, original.height * escala];
    tela.getContext('2d')!.drawImage(original, 0, 0, tela.width, tela.height);
    imagem = tela.toDataURL('image/jpeg', 0.6);
  }
  return imagem.replace(/^data:[^,]*,/, '');
}

/** "30/12/2026 08:00" para "2026-12-30 08:00". */
const paraOServidor = (texto: string) => texto.trim().replace(/^(\d{2})\/(\d{2})\/(\d{4})/, '$3-$2-$1');

type Props = { nota: Nota; enviar: (corpo: () => Promise<Record<string, unknown> | undefined>) => void };

/** Qual CT-e, quando a Nota tem mais de um que aceita a ação. */
function useCte(nota: Nota, acao: typeof INSUCESSO | typeof CANCELAR_INSUCESSO) {
  const { e } = useEstilos();
  const ctes = nota.documentos.filter((d) => d.chave && nota.acoes?.[acao]?.chaves?.includes(d.chave));
  const [escolhida, setEscolhida] = useState<string>();
  const chave = ctes.length === 1 ? ctes[0].chave : escolhida;
  const deQuem = (d: Documento) => {
    const entrega = nota.entregas?.[Number(d.grupo) - 1];
    return entrega ? paraOnde(nota, entrega) : `${doEstado(d)}${d.numero ? `, número ${d.numero}` : ''}`;
  };
  const pergunta = ctes.length > 1 ? (
    <Escolha e={e} rotulo="De qual entrega?" opcoes={Object.fromEntries(ctes.map((d) => [d.chave!, deQuem(d)]))} valor={chave} mudar={setEscolhida} />
  ) : null;
  return { e, chave, pergunta };
}

export function Insucesso({ nota, enviar }: Props) {
  const { e, chave, pergunta } = useCte(nota, INSUCESSO);
  // A viagem do Frete já anotou a chegada: a hora e o código da foto vêm dela, e a tela não pede de novo.
  const { tentativa_em: chegada, tentativa_hash: comFoto } = nota.documentos.find((d) => d.chave && d.chave === chave) ?? {};
  const [motivo, setMotivo] = useState('');
  const [justificativa, setJustificativa] = useState('');
  const [quando, setQuando] = useState('agora');
  const [hora, setHora] = useState('');
  // Um CT-e só para várias entregas: o app não adivinha qual carga voltou.
  const [voltaram, setVoltaram] = useState<string[]>([]);
  const cargas = nota.simplificado ? ((nota.entregas ?? []) as Record<string, string>[]).filter((x) => x.nfes) : [];
  const letras = justificativa.trim().length;
  const falta = !chave || (cargas.length > 1 && !voltaram.length) || !motivo || (motivo === '4' && (letras < 25 || letras > 250)) || (!chegada && quando === 'antes' && !hora.trim());
  return (
    <View>
      <Text style={e.texto}>Registre na SEFAZ que você tentou entregar. A nota continua valendo e nada é cancelado.</Text>
      {pergunta}
      {cargas.length > 1 ? (
        <>
          <Text style={e.texto}>Qual entrega não deu certo?</Text>
          {cargas.map((x) => (
            <Marcar key={x.nfes} marcado={voltaram.includes(x.nfes)} texto={paraOnde(nota, x)}
              mudar={() => setVoltaram((v) => (v.includes(x.nfes) ? v.filter((n) => n !== x.nfes) : [...v, x.nfes]))} />
          ))}
        </>
      ) : null}
      <Escolha e={e} rotulo="Por que não deu certo?" opcoes={MOTIVOS} valor={motivo} mudar={setMotivo} />
      {motivo === '4' ? <Campo e={e} rotulo="O que aconteceu (de 25 a 250 letras)" valor={justificativa} mudar={setJustificativa} maxLength={250} /> : null}
      {chegada ? <Text style={e.texto}>{`Você tentou em ${dataHora(chegada)}, como ficou anotado na viagem.`}</Text> : <Escolha e={e} rotulo="Quando você tentou?" opcoes={{ agora: 'Agora', antes: 'Mais cedo' }} valor={quando} mudar={setQuando} />}
      {!chegada && quando === 'antes' ? <Campo e={e} rotulo="Dia e hora de Brasília (30/12/2026 08:00)" formato="data_hora" valor={hora} mudar={setHora} /> : null}
      <Text style={e.texto}>{comFoto ? 'A foto da viagem já serve: a SEFAZ recebe só um código dela.' : 'Fotografe o lugar da entrega ou o papel da recusa. Guarde a foto: a SEFAZ recebe só um código dela, e o app não fica com ela.'}</Text>
      <Botao e={e} texto={comFoto ? 'Registrar' : 'Tirar a foto e registrar'} ocupado={falta} acao={() => enviar(async () => {
        const foto = comFoto ? undefined : await fotografar();
        return comFoto || foto ? { chave, motivo, ...(cargas.length > 1 ? { nfes: voltaram.flatMap((n) => n.split(',')) } : {}), ...(foto ? { foto } : {}), ...(motivo === '4' ? { justificativa } : {}), ...(!chegada && quando === 'antes' ? { tentativa_em: paraOServidor(hora) } : {}) } : undefined;
      })} />
    </View>
  );
}

export function CancelarInsucesso({ nota, enviar }: Props) {
  const { e, chave, pergunta } = useCte(nota, CANCELAR_INSUCESSO);
  return (
    <View>
      <Text style={e.texto}>Use se o registro foi um erro. A nota continua valendo, e você pode registrar de novo.</Text>
      {pergunta}
      <Botao e={e} texto="Cancelar o registro" ocupado={!chave} acao={() => enviar(async () => ({ chave }))} />
    </View>
  );
}
