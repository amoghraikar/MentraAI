import 'package:flutter/material.dart';

/// Semantic design colors for Mentra Workspace.
/// Minimal, calm Notion-inspired neutral palette with restrained blue accents.
abstract class AppColors {
  // Primary Accent Palette (Calm Muted Blue — Notion aesthetic)
  static const Color primary = Color(0xFF2383E2);         // Notion Blue (Light Mode)
  static const Color primaryHover = Color(0xFF1B6EC2);    // Primary Hover
  static const Color primarySoft = Color(0xFFEAF3FC);     // Subtle blue tint
  static const Color primaryDark = Color(0xFF529CCA);     // Calm Muted Blue (Dark Mode)
  static const Color primaryDarkHover = Color(0xFF4289B5);
  static const Color primarySubtle = Color(0xFFEAF3FC);
  static const Color primarySubtleDark = Color(0xFF1C2B38);
  static const Color primaryBorderDark = Color(0xFF2A4256);

  // Brand Legacy Compatibility Aliases
  static const Color brandPine = Color(0xFF1B4F7A);
  static const Color brandForest = Color(0xFF2383E2);
  static const Color brandSage = Color(0xFF529CCA);
  static const Color brandSteel = Color(0xFF8B949E);
  static const Color brandCream = Color(0xFFF7F6F3);

  // Status & Telemetry Accents (Soft, restrained Notion tones)
  static const Color success = Color(0xFF448361);         // Muted Sage Green
  static const Color successSubtle = Color(0xFFEDF3EC);
  static const Color warning = Color(0xFFCB912F);         // Warm Amber
  static const Color warningSubtle = Color(0xFFFBF3DB);
  static const Color error = Color(0xFFD44C47);           // Muted Coral Red
  static const Color errorSubtle = Color(0xFFFDEBEC);
  static const Color info = Color(0xFF2383E2);            // Informational Blue
  static const Color infoSubtle = Color(0xFFEAF3FC);

  // Special Feature Accents
  static const Color focusAccent = Color(0xFF2383E2);     // Focus state accent
  static const Color aiAccent = Color(0xFF6E62E5);        // Subtle indigo for AI
  static const Color aiAccentSubtle = Color(0xFFF3F2FD);
  static const Color aiAccentDark = Color(0xFF9189F0);
  static const Color accent = Color(0xFF529CCA);
  static const Color accentSubtle = Color(0xFFEAF3FC);

  // Light Palette (Clean Notion Paper)
  static const Color lightCanvas = Color(0xFFFFFFFF);     // Workspace background
  static const Color lightBackground = Color(0xFFFFFFFF); // Clean white base
  static const Color lightSurface = Color(0xFFF7F6F3);    // Warm off-white surface
  static const Color lightSidebar = Color(0xFFF7F6F3);    // Calm Notion sidebar
  static const Color lightCard = Color(0xFFFFFFFF);       // Card background
  static const Color lightBorder = Color(0xFFE9E9E7);     // Hairline 1px border
  static const Color lightBorderStrong = Color(0xFFD6D6D3);
  static const Color lightBorderSubtle = Color(0xFFF1F1EF);
  static const Color lightHover = Color(0xFFEFEFED);      // Subtle hover state
  static const Color lightTextPrimary = Color(0xFF37352F);// Warm charcoal ink
  static const Color lightTextSecondary = Color(0xFF6F6E69);// Balanced secondary ink
  static const Color lightTextMuted = Color(0xFF9B9A97);  // Muted metadata text

  // Dark Palette (Calm Notion Neutral Charcoal)
  static const Color darkCanvas = Color(0xFF191919);      // Dark workspace
  static const Color darkSurface = Color(0xFF252525);     // Soft dark surface
  static const Color darkElevated = Color(0xFF2F2F2F);    // Elevated panel
  static const Color darkSidebar = Color(0xFF202020);     // Subtle dark sidebar
  static const Color darkCard = Color(0xFF252525);        // Dark card
  static const Color darkBorder = Color(0xFF333333);      // Restrained hairline border
  static const Color darkBorderStrong = Color(0xFF454545);
  static const Color darkBorderSubtle = Color(0xFF2A2A2A);
  static const Color darkHover = Color(0xFF2F2F2F);       // Subtle dark hover
  static const Color darkTextPrimary = Color(0xFFEBEBEA); // Soft off-white primary text
  static const Color darkTextSecondary = Color(0xFF9B9A97);// Balanced muted text
  static const Color darkTextMuted = Color(0xFF6F6E69);   // Quiet metadata text

  // Convenient standard aliases
  static const Color border = lightBorder;
  static const Color borderStrong = lightBorderStrong;
  static const Color surface = lightSurface;
  static const Color surfaceHover = lightHover;
  static const Color textPrimary = lightTextPrimary;
  static const Color textSecondary = lightTextSecondary;
  static const Color textMuted = lightTextMuted;
  static const Color darkAccent = primaryDark;
  static const Color darkSurfaceElevated = darkElevated;
}
