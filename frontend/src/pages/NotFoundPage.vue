<template>
  <main class="not-found">
    <h1>{{ $t('notFound.title') }}</h1>
    <p>
      <RouterLink to="/">{{ $t('notFound.back') }}</RouterLink>
    </p>
  </main>
</template>

<style scoped>
.not-found {
  max-width: 40rem;
  margin: 12vh auto 0;
  padding: 0 1rem;
}
</style>
