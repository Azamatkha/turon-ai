export type AdminRole = "Xodim" | "Admin";
// Holat ustuni endi onlayn/oflayn ko'rsatadi (avval hamma "Faol" edi)
export type AdminStatus = "Online" | "Offline";
export type AdminView = "dashboard" | "users" | "reports" | "telegramBot" | "disliked" | "questions" | "audit" | "backups" | "system" | "safety" | "webAnswers" | "eval" | "faceIdLogs" | "knowledgeList" | "pdfUpload" | "guides" | "edoStructure" | "apiDocs";

export interface AdminUser {
  id: string;
  name: string;
  handle: string;
  dept: string;
  // Departament ichidagi aniq bo'limi (faqat tarkibiy tuzilmadan)
  unit?: string;
  // Departament va lavozim tarkibiy tuzilmadan olingan — qo'lda o'zgartirilmaydi
  fromStructure?: boolean;
  role: AdminRole;
  status: AdminStatus;
  // Mobil ilovada Face-ID verifikatsiyasidan o'tganmi (admin qo'lda ham tasdiqlay oladi)
  verified: boolean;
  // Verifikatsiya ma'lumotlari — admin tahrirlash oynasi uchun
  pnfl?: string;
  patronym?: string;
  docSeria?: string;
  docNumber?: string;
  birthDate?: string;
  position?: string;
  // Kontaktlar: phone "+998991234567" ko'rinishida, ipNumber 1-4 xonali
  phone?: string;
  ipNumber?: string;
  // Admin qo'ygan kalit so'zlar: "edo", "ip telefoniya"
  keywords?: string[];
}
