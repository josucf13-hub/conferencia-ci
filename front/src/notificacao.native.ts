// A notificação do celular (#121), no app instalado do Frete. O endereço registrado é o do Google (Android) ou o da Apple
// (iPhone), direto: o serviço de push da Expo não entra. Ele vale enquanto esta sessão durar (rota.nucleo.avisos).
//
// Ainda não liga num aparelho de verdade: faltam as contas do Google e da Apple (docs/como-testar.md). Sem elas, `ligar`
// explica, e os avisos continuam na tela e no e-mail.
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';
import { useEffect } from 'react';

import { chamar } from './api';
import { logado, SO_NOTA } from './servidor.native';

const NEGADA = 'O aparelho não deixou mostrar notificação. Libere as notificações nos ajustes do aparelho e toque de novo.';
const FORA = 'A notificação não ligou neste celular. Os avisos continuam nesta tela e no seu e-mail.';

export const TEM = !SO_NOTA; // o app da Nota (#126) não recebe aviso do Frete

if (TEM) // com o app aberto também aparece
  Notifications.setNotificationHandler({
    handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: true, shouldSetBadge: false }),
  });

export const ligada = async () => (await Notifications.getPermissionsAsync()).granted;

/** O pedido do sistema, só depois que a pessoa toca no botão da tela Avisos. */
export async function ligar() {
  if (!TEM) return;
  await canal(); // no Android 13 ou mais novo, o pedido só aparece se já há um canal
  if (!(await Notifications.requestPermissionsAsync()).granted) throw new Error(NEGADA);
  await registrar();
}

/** Ao abrir o app e ao entrar: o sistema troca o endereço às vezes, e a sessão nova é de quem acabou de entrar. */
export async function registrar() {
  if (!TEM || !(await logado()) || !(await ligada())) return;
  await canal();
  const { data, type } = await Notifications.getDevicePushTokenAsync().catch(() => {
    throw new Error(FORA);
  });
  await chamar('rota.nucleo.avisos.registrar_celular', { token: data, sistema: type });
}

const canal = () => Notifications.setNotificationChannelAsync('avisos', { name: 'Avisos', importance: Notifications.AndroidImportance.HIGH });

/** O toque na notificação abre a tela Avisos, também com o app fechado. */
export function useToque(pronto: boolean) {
  const resposta = Notifications.useLastNotificationResponse();
  useEffect(() => {
    if (!TEM || !pronto || !resposta) return;
    Notifications.clearLastNotificationResponse();
    logado().then((sim) => sim && router.push('/frete/avisos'));
  }, [pronto, resposta]);
}
