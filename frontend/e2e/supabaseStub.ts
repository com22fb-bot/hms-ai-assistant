// Solo para pruebas E2E locales: sesión sintética, sin red.
export const supabase = {
  auth: {
    getSession: async () => ({ data: { session: { access_token: "e2e-token" } }, error: null }),
    updateUser: async () => ({ data: {}, error: null }),
    onAuthStateChange: () => ({ data: { subscription: { unsubscribe() {} } } }),
  },
};
